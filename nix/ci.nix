# The test workflows of every source, placed for this repository.
#
# A source exposes `ciTestWorkflows`, an attrset of workflow values written
# for its own directory. Each one renders to
# `.github/workflows/<source>-<name>.yml`, with the source as the working
# directory of every `run:` step. An action does not read that default, so a
# relative `path` or `files` it takes gets the source's directory in front.
#
# Tests run only here. A source's own repository has no workflow.
# nixidae/nixidae#4.
{
  lib,
  pkgs,
  ghanix,
  nixvenv,
  sets,
  # Two steps that follow every Nix install: nix/remote-builder.nix, and
  # nixidae.cachix.org, which a job reads. `cache.yml` pushes the packages.
  remoteBuilder,
  cachix,
}:
let
  relative = p: p != "" && !(lib.hasPrefix "/" p) && !(lib.hasPrefix "~" p) && !(lib.hasPrefix "$" p);

  placePaths =
    source: value:
    lib.concatMapStringsSep "\n" (line: if relative line then "${source}/${line}" else line) (
      lib.splitString "\n" value
    );

  placeStep =
    source: step:
    if step ? uses && step ? "with" then
      step
      // {
        "with" = lib.mapAttrs (
          key: value:
          if
            builtins.elem key [
              "path"
              "files"
            ]
            && builtins.isString value
          then
            placePaths source value
          else
            value
        ) step."with";
      }
    else
      step;

  runsAction = action: step: lib.hasPrefix "${action}@" (step.uses or "");

  # Both go in here, and not in each source: tests run only in this
  # repository. A source with a cachix step of its own keeps that one.
  afterNixInstall =
    steps:
    lib.concatMap (
      step:
      [ step ]
      ++ lib.optionals (runsAction "cachix/install-nix-action" step) (
        [ remoteBuilder ] ++ lib.optional (!lib.any (runsAction "cachix/cachix-action") steps) cachix
      )
    ) steps;

  # A push or a pull request starts no source's tests: main moves about 27
  # times a day, and every source ran on each push. A workflow that asked for
  # one runs once a day instead, and every workflow runs by hand
  # (`gh workflow run`). A pushed tag still starts its workflow: nixkube
  # releases on one. The root's `checks` and `josh export` stay on push.
  daily =
    name:
    let
      minute = lib.mod (lib.fromHexString (
        builtins.substring 0 4 (builtins.hashString "sha256" name)
      )) 120;
    in
    "${toString (lib.mod minute 60)} ${toString (4 + minute / 60)} * * *";

  triggers =
    name: on:
    let
      tags = on.push.tags or null;
    in
    removeAttrs on [
      "push"
      "pull_request"
    ]
    // lib.optionalAttrs (tags != null) { push.tags = tags; }
    // lib.optionalAttrs ((on ? push || on ? pull_request) && !(on ? schedule)) {
      schedule = [ { cron = daily name; } ];
    }
    // {
      workflow_dispatch = on.workflow_dispatch or null;
    };

  # A run on a `ci/` branch tests one commit by hand (`ci run`), and the
  # branch exists only for that run. This job deletes it when the run ends,
  # whatever the outcome. One branch per dispatch, so no other run needs it.
  deleteScratchBranch = jobs: {
    needs = lib.attrNames jobs;
    "if" = "always() && startsWith(github.ref, 'refs/heads/ci/')";
    runs-on = "ubuntu-24.04";
    timeout-minutes = 5;
    permissions.contents = "write";
    steps = [
      {
        name = "Delete the scratch branch";
        # No checkout, so the source's directory does not exist.
        working-directory = ".";
        env.GH_TOKEN = "\${{ github.token }}";
        run = ''gh api --method DELETE "repos/$GITHUB_REPOSITORY/git/refs/heads/$GITHUB_REF_NAME"'';
      }
    ];
  };

  place =
    source: workflow:
    workflow
    // {
      name = "${source}: ${workflow.name or "CI"}";
      on = triggers "${source}: ${workflow.name or "CI"}" workflow.on;
      defaults = lib.recursiveUpdate (workflow.defaults or { }) { run.working-directory = source; };
      jobs =
        lib.mapAttrs (
          _: job:
          job
          // lib.optionalAttrs (job ? steps) { steps = afterNixInstall (map (placeStep source) job.steps); }
        ) workflow.jobs
        // {
          delete-scratch-branch = deleteScratchBranch workflow.jobs;
        };
    };

  workflows = lib.concatMapAttrs (
    source: set:
    lib.mapAttrs' (
      name: workflow: lib.nameValuePair "${source}-${name}" (place source workflow)
    ) set.ciTestWorkflows
  ) sets;

  files = lib.mapAttrs (
    name: workflow:
    pkgs.runCommand "${name}.yml"
      {
        nativeBuildInputs = [
          (nixvenv {
            python = pkgs.python3;
            packages = ps: [ ps.pyyaml ];
            executables = [ "python3" ];
          })
        ];
        value = builtins.toJSON workflow;
        passAsFile = [ "value" ];
      }
      ''
        {
          echo "# GENERATED FILE -- do not edit by hand."
          echo "# Edit the source's ciTestWorkflows, then run: nix run --file . ci-workflow-update"
          python3 ${ghanix.lib.toYamlScript} "$valuePath"
        } > $out
      ''
  ) workflows;

  sources = lib.attrNames sets;
in
{
  inherit workflows files;

  # Writes every rendered file, and removes a `<source>-*.yml` that no
  # workflow renders to any more.
  update = pkgs.writeShellScriptBin "ci-workflow-update" ''
    set -euo pipefail
    # A secondary jj workspace has no .git. nixidae/nixidae#18.
    if ! root=$(${lib.getExe pkgs.jujutsu} root 2>/dev/null) &&
      ! root=$(${lib.getExe pkgs.git} rev-parse --show-toplevel 2>/dev/null); then
      echo "ci-workflow-update: $PWD is in no jj workspace and no git checkout" >&2
      exit 1
    fi
    cd "$root/.github/workflows"
    for source in ${lib.escapeShellArgs sources}; do
      rm -f "$source"-*.yml
    done
    ${lib.concatStrings (
      # coreutils' cp: `--no-preserve` is GNU's, and macOS's cp refuses it.
      lib.mapAttrsToList (
        name: file: "${pkgs.coreutils}/bin/cp --no-preserve=mode ${file} ${name}.yml\n"
      ) files
    )}
  '';

  # Does every committed file still say what its source says? Parsed, so key
  # order and quoting cannot fail it. yq reads YAML 1.2, where `on:` is a
  # string key.
  check =
    pkgs.runCommand "ci-workflows-in-step"
      {
        nativeBuildInputs = [
          pkgs.yq-go
          pkgs.jq
        ];
        committed = ../.github/workflows;
      }
      (
        ''
          for source in ${lib.escapeShellArgs sources}; do
            for file in "$committed/$source"-*.yml; do
              [ -e "$file" ] || continue
              case " ${toString (lib.attrNames files)} " in
                *" $(basename "$file" .yml) "*) ;;
                *) echo "$file renders from nothing. Run: nix run --file . ci-workflow-update" >&2; exit 1 ;;
              esac
            done
          done
        ''
        + lib.concatStrings (
          lib.mapAttrsToList (name: workflow: ''
            if [ ! -e "$committed/${name}.yml" ]; then
              echo ".github/workflows/${name}.yml is missing. Run: nix run --file . ci-workflow-update" >&2
              exit 1
            fi
            yq --output-format=json '.' "$committed/${name}.yml" | jq --sort-keys . > committed.json
            jq --sort-keys . < ${pkgs.writeText "${name}.json" (builtins.toJSON workflow)} > rendered.json
            if ! diff --unified committed.json rendered.json; then
              echo ".github/workflows/${name}.yml disagrees with its source. Run: nix run --file . ci-workflow-update" >&2
              exit 1
            fi
          '') workflows
        )
        + ''
          # The workflows written by hand too.
          for file in "$committed"/*.yml; do
            yq --output-format=json '.' "$file" | jq --raw-output '
              def runs($action): any(.steps[]?; (.uses // "") | startswith($action + "@"));
              .jobs | to_entries[]
              | select(.value | runs("cachix/install-nix-action"))
              | select(.value | any(.steps[]; ((.uses // "") | startswith("cachix/cachix-action@")) and .with.name == "nixidae") | not)
              | .key
            ' > without-cache
            if [ -s without-cache ]; then
              echo "$(basename "$file"): these jobs install Nix and do not use nixidae.cachix.org:" >&2
              cat without-cache >&2
              exit 1
            fi
          done
          touch $out
        ''
      );
}
