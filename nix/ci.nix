# The test workflows of every source, placed for this repository.
#
# A source exposes `ciTestWorkflows`, an attrset of workflow values written
# for its own directory. Each one renders to
# `.github/workflows/<source>-<name>.yml`, with the source as the working
# directory of every `run:` step. An action does not read that default, so a
# relative `path` or `files` it takes gets the source's directory in front.
#
# A source writes what ghanix's `evalWorkflow` takes, and this file evaluates it:
# `nixDefaults` can then reach the `ghanix` options of each job.
#
# Tests run only here. A source's own repository has no workflow.
# nixidae/nixidae#4.
{
  lib,
  pkgs,
  ghanix,
  nixvenv,
  sets,
  # nix/remote-builder.nix.
  remoteBuilder,
}:
let
  # `.github/actions/nix`: pynixd as the daemon of a workflow written by hand, with
  # nixidae.cachix.org and the job's GitHub Actions cache. A local action, so that
  # those workflows do not each hold a copy of ghanix's install step.
  rootAction = {
    name = "Install pynixd";
    description = "pynixd as the Nix daemon, with nixidae.cachix.org and the GitHub Actions cache";
    runs = {
      using = "composite";
      steps =
        map
          (
            step:
            # GitHub refuses a cap on a step of a composite action, and wants a shell on each `run`.
            removeAttrs step [ "timeout-minutes" ]
            // lib.optionalAttrs (step ? run) { shell = step.shell or "bash"; }
          )
          (
            with ghanix.lib.steps;
            [
              ghaCacheCredentials
              (installPynixd {
                tarball = "https://github.com/nixidae/nixidae/releases/download/pynixd-installer";
                ghaCache = true;
                # What a source's package may need. An experimental feature that no build asks for does nothing.
                experimentalFeatures = [
                  "nix-command"
                  "flakes"
                  "ca-derivations"
                  "dynamic-derivations"
                ];
                settings = ghanix.lib.withCachixCaches {
                  nixidae = "nixidae.cachix.org-1:uCaVnitr9gF6HEQsBCFO7nAFaTpKMq9kiIFFvmh1tuA=";
                } { };
              })
            ]
          );
    };
  };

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

  # What a job that installs Nix gets here, and not in each source: tests run only in this
  # repository. A job that says otherwise wins, and says why. `cache.yml` pushes the packages, so a
  # job only reads nixidae.cachix.org until it sets `nix.cachix.skipPush = false`.
  nixDefaults =
    { config, ... }:
    let
      default = lib.mkIf config.nix.install.enable;
    in
    {
      nix.install.daemon = default (lib.mkDefault "pynixd");
      nix.install.pynixdGhaCache = default (lib.mkDefault true);
      nix.cachix.enable = default (lib.mkDefault true);
      nix.cachix.skipPush = default (lib.mkDefault true);
      remoteBuilder = default (lib.mapAttrs (_: lib.mkDefault) ({ enable = true; } // remoteBuilder));
    };

  evaluate =
    workflow:
    ghanix.lib.evalWorkflow (
      workflow
      // {
        jobs = lib.mapAttrs (
          _: job:
          job
          // {
            ghanix = lib.mkMerge [
              nixDefaults
              (job.ghanix or { })
            ];
          }
        ) workflow.jobs;
      }
    );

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
  # Run again on GitHub, a run finds its branch gone. That is no failure; no answer is one.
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
        run = ''
          gh api --method DELETE "repos/$GITHUB_REPOSITORY/git/refs/heads/$GITHUB_REF_NAME" ||
            [ "$(gh api "repos/$GITHUB_REPOSITORY/git/matching-refs/heads/$GITHUB_REF_NAME" --jq length)" = 0 ]
        '';
      }
    ];
  };

  place =
    source: written:
    let
      workflow = evaluate written;
      name = "${source}: ${workflow.name or "CI"}";
      inputs = workflow.on.workflow_dispatch.inputs or { };
      # The inputs that run a part of a workflow. `pins land` must not take
      # such a run for the workflow's result, and knows it by its name.
      narrowing = lib.filter (input: inputs ? ${input}) [
        "select"
        "jobs"
      ];
    in
    lib.optionalAttrs (narrowing != [ ]) {
      run-name = ghanix.lib.narrowedRunName (lib.head narrowing);
    }
    // workflow
    // {
      inherit name;
      on = triggers name workflow.on;
      defaults.run.working-directory = source;
      jobs =
        lib.mapAttrs (_: job: job // { steps = map (placeStep source) job.steps; }) workflow.jobs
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

  render =
    name: comment: value:
    pkgs.runCommand "${name}.yml"
      {
        nativeBuildInputs = [
          (nixvenv {
            python = pkgs.python3;
            packages = ps: [ ps.pyyaml ];
            executables = [ "python3" ];
          })
        ];
        value = builtins.toJSON value;
        passAsFile = [ "value" ];
      }
      ''
        {
          echo "# GENERATED FILE -- do not edit by hand."
          echo "# ${comment}, then run: nix run --file . ci-workflow-update"
          python3 ${ghanix.lib.toYamlScript} "$valuePath"
        } > $out
      '';

  files = lib.mapAttrs (name: render name "Edit the source's ciTestWorkflows") workflows;
  rootActionFile = render "action" "Edit rootAction in nix/ci.nix" rootAction;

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
    mkdir -p ../actions/nix
    ${pkgs.coreutils}/bin/cp --no-preserve=mode ${rootActionFile} ../actions/nix/action.yml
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
        committedAction = ../.github/actions/nix/action.yml;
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
          yq --output-format=json '.' "$committedAction" | jq --sort-keys . > committed.json
          jq --sort-keys . < ${pkgs.writeText "action.json" (builtins.toJSON rootAction)} > rendered.json
          if ! diff --unified committed.json rendered.json; then
            echo ".github/actions/nix/action.yml disagrees with nix/ci.nix. Run: nix run --file . ci-workflow-update" >&2
            exit 1
          fi

          # The workflows written by hand too.
          for file in "$committed"/*.yml; do
            # GitHub answers a larger file with a run that has no job and no message.
            if [ "$(stat --dereference --format=%s "$file")" -gt 512000 ]; then
              echo "$(basename "$file") is over GitHub's limit of 512,000 bytes" >&2
              exit 1
            fi
            yq --output-format=json '.' "$file" | jq --raw-output '
              def runs($action): any(.steps[]?; (.uses // "") | startswith($action + "@"));
              .jobs | to_entries[]
              | select(.value |
                  (runs("cachix/install-nix-action")
                    and (any(.steps[]; ((.uses // "") | startswith("cachix/cachix-action@")) and .with.name == "nixidae") | not))
                  or any(.steps[]?; (.env.PYNIXD_NIX_CONF // "nixidae.cachix.org") | contains("nixidae.cachix.org") | not))
              | .key
            ' > without-cache
            if [ -s without-cache ]; then
              echo "$(basename "$file"): these jobs install Nix and do not use nixidae.cachix.org:" >&2
              cat without-cache >&2
              exit 1
            fi
            # The upload queue goes away with the runner.
            yq --output-format=json '.' "$file" | jq --raw-output '
              .jobs | to_entries[]
              | select(.value | any(.steps[]?; .uses == "./.github/actions/nix"))
              | select(.value.steps[-1] | (.if == "always()" and ((.run // "") | startswith("pynixd gha-cache wait"))) | not)
              | .key
            ' > without-wait
            if [ -s without-wait ]; then
              echo "$(basename "$file"): the last step of these jobs is not an always() \`pynixd gha-cache wait\`:" >&2
              cat without-wait >&2
              exit 1
            fi
          done
          touch $out
        ''
      );
}
