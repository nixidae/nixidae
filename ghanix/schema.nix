# NixOS-module-system schema for GitHub Actions workflows. Deliberately
# generic -- nothing here is pynix-specific, so this file could be
# dropped into any other Nix project rendering its own CI with the same
# toYAML-based approach.
#
# Jobs are naturally a YAML mapping (keyed by job id, order irrelevant --
# execution order comes from `needs:`, not declaration order), so `jobs` is
# `attrsOf submodule`. Steps are naturally an ordered YAML sequence, so
# `steps` is `listOf submodule` -- a plain Nix list is already ordered, so
# there's no need for an artificial "order" field the way an attrsOf-keyed
# collection of steps would need one.
#
# Every GHA key used here (`runs-on`, `"if"`, `"with"`) is used verbatim as
# the option name: hyphenated and keyword-clashing attribute names both work
# fine as Nix attribute names (quoted for keywords), so no separate
# Nix-name/YAML-name translation layer is needed.
{ lib }:
let
  inherit (lib) mkOption types;

  inherit (import ./steps.nix { inherit lib; }) steps withCachixCaches;

  # A whole value GitHub evaluates at run time, where a key takes one in place of a literal.
  expression = types.strMatching "^\\$\\{\\{.*}}$";

  /*
    Where each generated step lands in a job's `steps`.

    `types.listOf` concatenates its definitions in order of priority, so a
    step contributed at a number below 1000 comes before every step the
    caller wrote -- 1000 is what a plain list definition gets. The numbers
    are spaced so that a step added later can go between two of these
    without renumbering the rest.

    The order itself is not arbitrary. A checkout has to come first because
    everything after it reads the tree. Room is made before Nix installs,
    because the installer writes to the disk being cleared. The runner's
    own permissions come before it too: pynixd proves `kvm` and `uid-range`
    with a build when it starts, and a feature it could not prove sends each
    build that needs it to the remote store.
  */
  orders = {
    checkout = 100;
    freeDiskSpace = 200;
    userNamespaces = 250;
    openKvm = 260;
    installNix = 300;
    remoteBuilder = 350;
    cachix = 400;
    limits = 650;
    # After the job's own steps, at the default order 1000. The last two upload what the steps built.
    pynixdLog = 1850;
    pushBuilt = 1900;
    ghaCacheWait = 2000;
  };

  /*
    The steps a job asks for by name rather than by writing them out.

    Everything here was copied between repositories before it was an
    option, and the copies drifted: the user-namespace step existed in
    three places with three bodies, and the job that needed it most did not
    have it at all.

    This whole set lives under one attribute on purpose. `evalWorkflow`
    strips exactly `ghanix` from each job before rendering, because a job
    is freeform -- every other key it carries goes to GitHub verbatim, and
    a key GitHub does not know makes it reject the workflow at load, long
    after any check here has passed.
  */
  runnerModule = {
    options = {
      checkout = {
        enable = mkOption {
          type = types.bool;
          default = false;
          description = "Check the repository out before anything else runs.";
        };
        ref = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Ref to check out. GitHub's default is the ref that triggered the run.";
        };
        fetchDepth = mkOption {
          type = types.nullOr types.int;
          default = null;
          description = ''
            Commits to fetch. The default checkout is a single commit, so a
            job that reads a range of them needs `0`, meaning all of them.
          '';
        };
        timeoutMinutes = mkOption {
          type = types.int;
          default = 10;
          description = "Cap on the checkout step.";
        };
      };

      freeDiskSpace = {
        enable = mkOption {
          type = types.bool;
          default = true;
          description = ''
            Delete the toolchains and browsers the runner image ships.

            On by default. A job here builds Nix derivations: it does not run
            dotnet, Android, Julia, PowerShell or a browser, so none of what
            `lib.removable` lists is ever the right thing to keep. Leaving
            it in place only makes a job's free space depend on what GitHub
            decided to bundle that month.

            Turn it off for a job whose closure is small enough that the step
            costs more than it returns.
          '';
        };
        timeoutMinutes = mkOption {
          type = types.int;
          default = 10;
          description = "Cap on the step.";
        };
      };

      nix = {
        install = {
          enable = mkOption {
            type = types.bool;
            default = false;
            description = "Install Nix with `cachix/install-nix-action`.";
          };
          experimentalFeatures = mkOption {
            type = types.listOf types.str;
            default = [
              "nix-command"
              "flakes"
            ];
            description = "What the installed Nix has to allow.";
          };
          settings = mkOption {
            type = types.attrsOf (
              types.oneOf [
                types.bool
                types.int
                types.str
                (types.listOf types.str)
              ]
            );
            default = { };
            example = {
              trusted-users = [
                "root"
                "runner"
              ];
              max-jobs = 1;
            };
            description = ''
              Everything else the installed Nix should hold, as nix.conf
              keys. A list joins on spaces.

              `substituters` and `trusted-public-keys` belong here, and so
              does `trusted-users`: a daemon ignores a substituter that a
              user it does not trust asks for, so a project with a cache of
              its own needs all three or it gets none of them.

              `access-tokens` already holds `github.com=''${{ github.token }}`.
              A key named here replaces the default for that key.
            '';
          };
          uidRange = mkOption {
            type = types.bool;
            default = false;
            description = ''
              Offer the `uid-range` system feature: a build that asks for
              it runs as root with 65536 ids and a cgroup of its own, which
              systemd as PID 1 in a container needs. Turns on
              `auto-allocate-uids` and `use-cgroups`, and adds the feature
              through `extra-system-features`, so the runner keeps the
              features Nix detects for itself.
            '';
          };
          devNet = mkOption {
            type = types.bool;
            default = false;
            description = ''
              Put /dev/net in every build's sandbox, as nixpkgs' `devnet`
              feature asks, so a build can make tap devices: a container
              guest's uplink and LAN.
            '';
          };
          version = mkOption {
            type = types.nullOr types.str;
            default = null;
            example = "2.34.8";
            description = ''
              Which Nix to install. `null` takes the release that the
              action pins.

              Name one where a project's tests assume a single version of
              Nix on the machine. pynixd is the case: its client, the
              daemons its tests spawn and the `nix-daemon --stdio` that an
              `ssh-ng://` peer starts are all "the Nix on this machine",
              and they agree on a developer machine by construction. A
              runner that installs a newer one than the project pins puts
              two versions in one test, and the failure reads as a defect
              of the project. Sixteen tests answered

                  error: the daemon is missing the
                  'realisation-with-path-not-hash' protocol feature

              where the client was 2.34.8 and the ambient Nix was 2.35.2.
              `RemoteStore::queryRealisation` raises that, and only 2.35
              has it.

              The value is a release, and the step turns it into the
              installer URL that `releases.nixos.org` serves.
            '';
          };
          timeoutMinutes = mkOption {
            type = types.int;
            default = 15;
            description = "Cap on the install step.";
          };
          daemon = mkOption {
            type = types.enum [
              "nix"
              "pynixd"
            ];
            default = "nix";
            description = ''
              The daemon of the runner's store.

              `nix`: Nix from `cachix/install-nix-action`, with nix-daemon.
              `pynixd`: the pynixd tarball from `pynixdTarball`, with pynixd
              as the only daemon (nixidae/nixidae#1365). ghanix then also sets
              up `nix.cachix` and `remoteBuilder` itself, with no other action. The other options
              here mean the same for both, except `version`, which only
              `nix` takes: the tarball carries the Nix it was built with.
            '';
          };
          pynixdArtifact = mkOption {
            type = types.nullOr types.str;
            default = null;
            example = "pynixd-tarball-\${{ matrix.system }}";
            description = ''
              An artifact of this run that holds `pynixd-<system>.tar.zst`
              (`.tar.xz` on darwin), for `daemon = "pynixd"`. Set, the job installs that tarball and
              not `pynixdTarball`'s: a job tests a new tarball before the
              release carries it.
            '';
          };
          pynixdTarball = mkOption {
            type = types.str;
            default = "https://github.com/nixidae/nixidae/releases/download/pynixd-installer";
            description = ''
              The directory that holds `pynixd-<system>.tar.zst`
              (`.tar.xz` on darwin), for `daemon = "pynixd"`. Any URL curl reads, `file://` too: a job
              can install a tarball an earlier job built.
            '';
          };
          pynixdGhaCache = mkOption {
            type = types.bool;
            default = false;
            description = ''
              With `daemon = "pynixd"`: pynixd substitutes from the
              repository's GitHub Actions cache, and uploads each output it
              builds there, as magic-nix-cache does (nixidae/nixidae#1377).
              A step before the install hands pynixd the job's cache token,
              and a step after the job's own steps waits for the uploads.
            '';
          };
          macosVolume = mkOption {
            type = types.str;
            default = "case-insensitive";
            example = "case-sensitive";
            description = ''
              The APFS volume /nix is on a macOS runner, for
              `daemon = "pynixd"`: `case-insensitive` or `case-sensitive`.
              A string and not an enum, so a matrix can choose it
              (`''${{ matrix.volume }}`); the step refuses any other value.

              `case-insensitive` is macOS's default, and Nix's installer's.
              Nix then renames file names that differ in case alone
              (`use-case-hack`). `case-sensitive` holds the names a Linux
              store holds, so a store path moves to and from a Linux
              builder unchanged. The installer sets `use-case-hack` to
              match the volume.
            '';
          };
        };

        cachix = {
          enable = mkOption {
            type = types.bool;
            default = false;
            description = ''
              Read from a cachix cache, and write to it.

              Reading is unauthenticated, so a fork's pull request still
              gets the cache; only a run holding the secret writes.
            '';
          };
          name = mkOption {
            type = types.str;
            default = "nixidae";
            description = "The cache.";
          };
          extraPullNames = mkOption {
            type = types.listOf types.str;
            default = [ ];
            description = "More caches to read from. Nothing is pushed to them.";
          };
          publicKeys = mkOption {
            type = types.attrsOf types.str;
            default = { };
            example = {
              my-cache = "my-cache.cachix.org-1:uCaVnitr9gF6HEQsBCFO7nAFaTpKMq9kiIFFvmh1tuA=";
            };
            description = ''
              The public key of each cache in `name` and `extraPullNames`, by
              its name. Only `daemon = "pynixd"` needs it: `cachix-action`
              asks cachix.org for the key in each job. The key of `nixidae` is
              known.
            '';
          };
          useDaemon = mkOption {
            type = types.bool;
            default = false;
            description = ''
              Push through cachix's daemon rather than at the end of the job.
              Only for `daemon = "nix"`.
            '';
          };
          pushFilter = mkOption {
            type = types.nullOr types.str;
            default = null;
            example = "(-uml-test-)";
            description = ''
              A regular expression naming store paths *not* to push.

              For an output whose existence is the result of a test rather
              than a thing to reuse: push it, and the next run with the
              same inputs substitutes the answer instead of running the
              test.
            '';
          };
          skipPush = mkOption {
            type = types.nullOr types.bool;
            default = null;
            description = "Read only, never write.";
          };
          timeoutMinutes = mkOption {
            type = types.int;
            default = 15;
            description = ''
              Cap on the cachix step. With `daemon = "pynixd"`, that is the push
              at the end of the job.
            '';
          };
        };
      };

      remoteBuilder = {
        enable = mkOption {
          type = types.bool;
          default = false;
          description = ''
            Build on, and substitute from, a remote store over `ssh-ng://`.

            The runner keeps its memory for what runs on it -- a guest, a
            test driver -- and the remote store does the compiling. A run
            whose actor is not in `actors`, or that has no `secret`, skips
            the step and builds on the runner alone. So does a run that the
            store does not answer, with a warning.
          '';
        };
        uri = mkOption {
          type = types.str;
          example = "ssh-ng://gha@203.0.113.7:2234";
          description = "The remote store, without parameters.";
        };
        hostKey = mkOption {
          type = types.str;
          description = "The remote's SSH host key, as `base64 -w0` of its `.pub` line.";
        };
        secret = mkOption {
          type = types.str;
          description = "The repository secret that holds the private SSH key.";
        };
        actors = mkOption {
          type = types.listOf types.str;
          description = "The GitHub logins whose runs may use the remote store.";
        };
        systems = mkOption {
          type = types.listOf types.str;
          default = [ "x86_64-linux" ];
          description = "The systems the remote builds for.";
        };
        maxJobs = mkOption {
          type = types.int;
          default = 16;
          description = "How many builds the runner sends at once.";
        };
        speedFactor = mkOption {
          type = types.int;
          default = 2;
          description = "How much the runner prefers the remote over itself.";
        };
        supportedFeatures = mkOption {
          type = types.listOf types.str;
          default = [ ];
          description = ''
            The system features the remote offers. A build that needs a
            feature missing here builds on the runner.
          '';
        };
        substituterPriority = mkOption {
          type = types.int;
          default = 50;
          description = ''
            Its priority as a substituter. Lower is first, cache.nixos.org has
            40 and a cachix cache 41: before those, the remote would pay the
            bandwidth of what a CDN has.
          '';
        };
        timeoutMinutes = mkOption {
          type = types.int;
          default = 5;
          description = "Cap on the step.";
        };
      };

      userNamespaces = {
        enable = mkOption {
          type = types.bool;
          default = false;
          description = ''
            Let the runner open an unprivileged user namespace, which
            Ubuntu denies by default.

            Needed by the Nix sandbox, and by passt -- which unshares one
            before it serves a guest's uplink and exits if it cannot. So
            any job that boots a guest needs this, sandboxed or not.
          '';
        };
        timeoutMinutes = mkOption {
          type = types.int;
          default = 5;
          description = "Cap on the step.";
        };
      };

      openKvm = {
        enable = mkOption {
          type = types.bool;
          default = false;
          description = ''
            Let the runner user open /dev/kvm. x64 runners only; GitHub's
            ARM runners have no such device.
          '';
        };
        timeoutMinutes = mkOption {
          type = types.int;
          default = 5;
          description = "Cap on the step.";
        };
      };

      limits = {
        enable = mkOption {
          type = types.bool;
          default = false;
          description = ''
            Raise resource limits, soft and hard, for every step after this
            one. A runner's are set for a service, not for guests booting
            on it.
          '';
        };
        values = mkOption {
          type = types.attrsOf (types.either types.ints.positive (types.enum [ "unlimited" ]));
          default = {
            # virtiofsd holds one descriptor for each inode a guest knows,
            # and an unprivileged one cannot go past the hard limit. Past
            # it the guest gets ENFILE, "Too many open files in system", on
            # a guest whose own table is nearly empty (nixidae/nixidae#1798).
            # The kernel's default `fs.nr_open`, the most `setrlimit`
            # allows, and above the 1,000,000 virtiofsd asks for.
            nofile = 1048576;
            # QEMU locks guest memory for io_uring rings and vhost-user
            # devices; systemd's default of 8 MiB is a few rings.
            memlock = "unlimited";
            # Parallel suites and several guests' helpers fork a lot; a
            # refused fork reads as a random test failing.
            nproc = "unlimited";
          };
          description = ''
            `prlimit` resource names (`nofile`, `memlock`, `nproc`, `stack`,
            ...) and their new limit. A definition replaces the defaults, so
            repeat the ones still wanted.
          '';
        };
        timeoutMinutes = mkOption {
          type = types.int;
          default = 5;
          description = "Cap on the step.";
        };
      };

      deriveTimeout = {
        enable = mkOption {
          type = types.bool;
          default = false;
          description = ''
            Set the job's `timeout-minutes` from the caps of its steps.

            GitHub applies both caps and the smaller wins, so a job cap is
            not a second opinion about how long the work takes: it is a
            backstop for the time that belongs to no step. Derive it, and a
            raised step cap cannot leave a job cap behind that silently
            overrides it.

            The sum is a sum of worst cases, so the result is much larger
            than any run. That is correct for a backstop.

            An explicit `timeout-minutes` on the job still wins.

            This has to live here rather than in a caller, because a caller
            cannot see the steps these options contribute -- it holds only
            the ones it wrote. A sum taken before evaluation comes out
            short by exactly the steps it could not see.
          '';
        };
        slack = mkOption {
          type = types.int;
          default = 15;
          description = ''
            Minutes to add for the time no step covers.

            The post phase of an action is the real case:
            `cachix/cachix-action` pushes what the job built after the last
            step ends, and no step cap reaches it.
          '';
        };
      };
    };
  };

  stepModule = { ... }: {
    # Action `with:` shapes vary per-action and aren't worth modeling
    # exhaustively; freeform passthrough covers anything not listed below
    # (e.g. rare per-step keys like `shell` or `continue-on-error`).
    freeformType = types.attrsOf types.anything;
    options = {
      name = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = ''
          Display name for the step in the Actions UI. Steps without one
          show their `run`/`uses` command instead.
        '';
      };
      id = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = ''
          Step id, so later steps or job `outputs` can reference this
          step's outputs as `steps.<id>.outputs.*`.
        '';
      };
      uses = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Action to run, as `owner/repo@ref`. Mutually exclusive with `run` in practice.";
      };
      run = mkOption {
        type = types.nullOr types.lines;
        default = null;
        description = "Shell command(s) to run. Mutually exclusive with `uses` in practice.";
      };
      "if" = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "GitHub Actions expression gating whether this step runs, e.g. `\${{ !cancelled() }}`.";
      };
      "with" = mkOption {
        type = types.nullOr (types.attrsOf types.anything);
        default = null;
        example = {
          ref = "main";
        };
        description = "Inputs passed to the action named by `uses`. Shape varies per action, so this is intentionally untyped.";
      };
      env = mkOption {
        type = types.nullOr (types.attrsOf types.str);
        default = null;
        description = "Environment variables scoped to this step.";
      };
      timeout-minutes = mkOption {
        type = types.nullOr (types.either types.int expression);
        default = null;
        description = ''
          Minutes GitHub waits before killing this step: a number, or an
          expression such as `\''${{ fromJSON(inputs.minutes) }}`.

          A job-level cap answers "the job stopped". A step-level cap answers
          "which part of the job stopped", and it lets a long step sit beside
          a short one without giving the short one the slack of the long one:
          a 40-minute build and a 10-minute test suite under one 50-minute job
          cap let a hung suite run for 40 minutes.
        '';
      };
    };
  };

  jobModule =
    { config, ... }:
    {
      freeformType = types.attrsOf types.anything;
      options = {
        ghanix = mkOption {
          type = types.submodule runnerModule;
          default = { };
          description = ''
            Steps this job asks for by name. Each one it enables is put at
            the front of `steps`, in a fixed order, before every step the job
            wrote for itself. `nix.install.pynixdGhaCache` also adds a last
            step, which waits for the uploads.

            Stripped before rendering: nothing under here reaches GitHub.
          '';
        };

        runs-on = mkOption {
          type = types.either types.str (types.listOf types.str);
          default = "ubuntu-24.04";
          description = "Runner label(s) this job executes on.";
        };
        timeout-minutes = mkOption {
          type = types.nullOr types.int;
          default = null;
          description = ''
            Minutes GitHub waits before killing this job. Left unset, GitHub's
            default is six hours -- long enough that a job which hangs rather
            than fails burns most of a day of runner time before anyone sees a
            result, and reports nothing when it finally stops.
          '';
        };
        needs = mkOption {
          type = types.nullOr (types.either types.str (types.listOf types.str));
          default = null;
          description = "Job id(s) this job depends on; GitHub Actions waits for them and exposes their outputs.";
        };
        "if" = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "GitHub Actions expression gating whether this job runs.";
        };
        permissions = mkOption {
          type = types.nullOr (types.attrsOf types.str);
          default = null;
          example = {
            contents = "write";
          };
          description = "`GITHUB_TOKEN` permission scopes granted to this job.";
        };
        environment = mkOption {
          type = types.nullOr (types.attrsOf types.anything);
          default = null;
          example = {
            name = "github-pages";
          };
          description = "Deployment environment this job targets.";
        };
        concurrency = mkOption {
          type = types.nullOr (types.attrsOf types.anything);
          default = null;
          example = {
            group = "pages";
            cancel-in-progress = false;
          };
          description = "Concurrency group for this job, to serialize or cancel overlapping runs.";
        };
        strategy = mkOption {
          type = types.nullOr (types.attrsOf types.anything);
          default = null;
          example = {
            fail-fast = false;
            matrix.version = [
              "a"
              "b"
            ];
          };
          description = "Matrix/fail-fast strategy fanning this job out across multiple runs.";
        };
        outputs = mkOption {
          type = types.nullOr (types.attrsOf types.str);
          default = null;
          description = "Named outputs this job exposes to jobs that `need` it, as GitHub Actions expression strings.";
        };
        env = mkOption {
          type = types.nullOr (types.attrsOf types.str);
          default = null;
          description = ''
            Environment variables shared by every step of this job.

            This is where a workflow expression belongs. A value that reaches a
            step through `env` cannot become part of a command, and it keeps the
            `run` body free of `''${{ ... }}` -- which is what lets that body be
            a single line that calls a script.
          '';
        };
        steps = mkOption {
          type = types.listOf (types.submodule stepModule);
          default = [ ];
          description = "Ordered steps this job runs.";
        };
      };

      # The job's own cap, summed from the steps it ends up with -- the ones
      # `config.steps` below contributes included, which is the whole reason
      # this is here and not in a caller.
      #
      # `mkDefault`, so a job that states its own cap keeps it.
      config.timeout-minutes = lib.mkIf config.ghanix.deriveTimeout.enable (
        lib.mkDefault (
          lib.foldl' (
            total: step:
            total
            + (
              if builtins.isInt step.timeout-minutes then
                step.timeout-minutes
              else if step.timeout-minutes != null then
                throw ''
                  ghanix: a step's timeout-minutes is an expression, ${step.timeout-minutes},
                  so `ghanix.deriveTimeout` cannot sum the job's cap. Set the
                  job's timeout-minutes itself.
                ''
              else
                throw ''
                  ghanix: a step of this job declares no timeout-minutes, so
                  `ghanix.deriveTimeout` cannot sum the job's cap. Give the
                  step one, or set the job's timeout-minutes itself. The step
                  was:
                  ${builtins.toJSON step}
                ''
            )
          ) config.ghanix.deriveTimeout.slack config.steps
        )
      );

      # `lib.mkOrder` with an empty list rather than `lib.mkIf`: a definition
      # that contributes nothing is simpler than one that is not there, and
      # it keeps the order visible beside the condition.
      config.steps =
        let
          cfg = config.ghanix;
          pynixd = cfg.nix.install.enable && cfg.nix.install.daemon == "pynixd";
          cachix = cfg.nix.cachix;
          publicKeys = {
            nixidae = "nixidae.cachix.org-1:uCaVnitr9gF6HEQsBCFO7nAFaTpKMq9kiIFFvmh1tuA=";
          }
          // cachix.publicKeys;
          cachixKeys = lib.optionalAttrs cachix.enable (
            lib.genAttrs ([ cachix.name ] ++ cachix.extraPullNames) (
              name:
              publicKeys.${name}
                or (throw "ghanix: daemon = \"pynixd\" needs nix.cachix.publicKeys.${name}, the public key of ${name}.cachix.org")
            )
          );
          pushes =
            pynixd
            && cachix.enable
            && cachix.skipPush != true
            && (!cachix.useDaemon || throw "ghanix: nix.cachix.useDaemon is for daemon = \"nix\"");
        in
        lib.mkMerge [
          (lib.mkOrder orders.checkout (
            lib.optional cfg.checkout.enable (
              steps.checkout { inherit (cfg.checkout) ref fetchDepth timeoutMinutes; }
            )
          ))
          (lib.mkOrder orders.freeDiskSpace (
            lib.optional cfg.freeDiskSpace.enable (
              steps.freeDiskSpace { inherit (cfg.freeDiskSpace) timeoutMinutes; }
            )
          ))
          (lib.mkOrder orders.installNix (
            lib.optionals cfg.nix.install.enable (
              if cfg.nix.install.daemon == "nix" then
                [
                  (steps.installNix {
                    inherit (cfg.nix.install)
                      devNet
                      experimentalFeatures
                      settings
                      timeoutMinutes
                      uidRange
                      version
                      ;
                  })
                ]
              else if cfg.nix.install.version != null then
                throw "ghanix: nix.install.version names a Nix release, and daemon = \"pynixd\" installs the Nix in pynixd's tarball"
              else
                let
                  artifact = cfg.nix.install.pynixdArtifact;
                  # Outside the checkout, so no step's working directory sees it.
                  directory = "\${{ runner.temp }}/pynixd-tarball";
                in
                lib.optional (artifact != null) (
                  steps.downloadArtifact {
                    artifactName = artifact;
                    path = directory;
                  }
                )
                ++ lib.optional cfg.nix.install.pynixdGhaCache steps.ghaCacheCredentials
                ++ [
                  (steps.installPynixd {
                    tarball = if artifact != null then "file://${directory}" else cfg.nix.install.pynixdTarball;
                    ghaCache = cfg.nix.install.pynixdGhaCache;
                    recordBuilt = pushes;
                    settings =
                      if cachixKeys == { } then
                        cfg.nix.install.settings
                      else
                        withCachixCaches cachixKeys cfg.nix.install.settings;
                    inherit (cfg.nix.install)
                      devNet
                      experimentalFeatures
                      macosVolume
                      timeoutMinutes
                      uidRange
                      ;
                  })
                ]
            )
          ))
          (lib.mkOrder orders.remoteBuilder (
            lib.optional cfg.remoteBuilder.enable (
              steps.remoteBuilder {
                inherit (cfg.nix.install) daemon;
                inherit (cfg.remoteBuilder)
                  uri
                  hostKey
                  secret
                  actors
                  systems
                  maxJobs
                  speedFactor
                  supportedFeatures
                  substituterPriority
                  timeoutMinutes
                  ;
              }
            )
          ))
          (lib.mkOrder orders.cachix (
            lib.optional (cachix.enable && !pynixd) (
              steps.cachix {
                inherit (cfg.nix.cachix)
                  name
                  extraPullNames
                  useDaemon
                  pushFilter
                  skipPush
                  timeoutMinutes
                  ;
              }
            )
          ))
          (lib.mkOrder orders.userNamespaces (
            lib.optional cfg.userNamespaces.enable (
              steps.userNamespaces { inherit (cfg.userNamespaces) timeoutMinutes; }
            )
          ))
          (lib.mkOrder orders.openKvm (
            lib.optional cfg.openKvm.enable (steps.openKvm { inherit (cfg.openKvm) timeoutMinutes; })
          ))
          (lib.mkOrder orders.limits (
            lib.optional cfg.limits.enable (steps.limits { inherit (cfg.limits) values timeoutMinutes; })
          ))
          (lib.mkOrder orders.pynixdLog (lib.optional pynixd steps.pynixdLog))
          (lib.mkOrder orders.pushBuilt (
            lib.optional pushes (steps.pushBuilt { inherit (cachix) name pushFilter timeoutMinutes; })
          ))
          (lib.mkOrder orders.ghaCacheWait (
            lib.optional (pynixd && cfg.nix.install.pynixdGhaCache) steps.ghaCacheWait
          ))
        ];
    };

  workflowModule = {
    options = {
      name = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = ''
          Workflow display name, shown in the Actions UI.

          Optional, because GitHub's is: a workflow with no `name` is shown
          by its path instead. Adding one to a workflow that had none is not
          a cosmetic change -- `''${{ github.workflow }}` is that name, and a
          `concurrency` group built from it becomes a different group.
        '';
      };
      run-name = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "Deploy \${{ inputs.environment }}";
        description = ''
          The name of each run, shown in the Actions UI and answered by the
          API as `display_title`. It may read `github` and `inputs`, so a
          dispatched run can carry what its caller needs to find it again.
        '';
      };
      on = mkOption {
        type = types.attrsOf types.anything;
        description = ''
          Trigger configuration, passed through verbatim -- shape varies
          too widely across trigger types to usefully type.
        '';
      };
      env = mkOption {
        type = types.nullOr (types.attrsOf types.str);
        default = null;
        description = ''
          Environment variables shared by every job of this workflow.

          A setting that every job needs belongs here rather than in each job,
          so that a job added later cannot be the one that forgets it.
        '';
      };
      permissions = mkOption {
        type = types.nullOr (types.attrsOf types.str);
        default = null;
        example = {
          contents = "read";
        };
        description = ''
          `GITHUB_TOKEN` permission scopes for every job of this workflow.

          A job that sets its own `permissions` replaces this rather than
          adding to it, which is GitHub's rule and not this schema's.
        '';
      };
      concurrency = mkOption {
        type = types.nullOr (types.attrsOf types.anything);
        default = null;
        example = {
          group = "\${{ github.workflow }}-\${{ github.ref }}";
          cancel-in-progress = true;
        };
        description = ''
          Concurrency group for the whole workflow.

          `cancel-in-progress` here cancels a run that is still going when a
          new one starts, which is usually right for a branch and usually
          wrong for a tag: a cancelled run can stop halfway through
          publishing.
        '';
      };
      jobs = mkOption {
        type = types.attrsOf (types.submodule jobModule);
        default = { };
        description = ''
          Workflow jobs, keyed by job id. Order doesn't matter -- GitHub
          Actions schedules jobs from the `needs:` dependency graph, not
          declaration order.
        '';
      };
    };
  };

  # Recursively drops unset (null-default) option values so the rendered
  # YAML only contains keys a job/step actually set. The same trick
  # nixpkgs' own systemd module uses to turn unit-file option sets into INI
  # sections (`lib.filterAttrs (_: v: v != null)` in systemd/lib.nix's
  # attrsToSection) -- just applied recursively, since steps nest a list of
  # attrsets rather than a single flat one.
  #
  # Scoped to `jobs` only -- `on` is rendered verbatim, since a trigger
  # block can contain a deliberate `null` (e.g. a bare `workflow_dispatch`
  # with no inputs), which isn't an unset option.
  stripNulls =
    value:
    if builtins.isAttrs value then
      lib.mapAttrs (_: stripNulls) (lib.filterAttrs (_: v: v != null) value)
    else if builtins.isList value then
      map stripNulls value
    else
      value;

  # NixOS's own assertions/warnings option shape (nixos/modules/misc/
  # assertions.nix), vendored inline rather than imported from a nixpkgs
  # checkout path -- ghanix only ever needs `lib`, not a nixpkgs source
  # tree on disk. `lib.asserts.checkAssertWarn` below (used to check this
  # pair) is real, un-vendored nixpkgs library code; only this small
  # option-declaration pair is copied.
  assertionsModule = {
    options = {
      assertions = mkOption {
        type = types.listOf types.unspecified;
        internal = true;
        default = [ ];
        description = ''
          Conditions that must hold for workflow evaluation to succeed,
          along with the error messages to show when they don't.
        '';
      };
      warnings = mkOption {
        type = types.listOf types.str;
        internal = true;
        default = [ ];
        description = "Warnings to show during workflow evaluation.";
      };
    };
  };

  # A job with no steps is always an authoring mistake (a builder forgot to
  # set `steps`, or a conditional list ended up empty) -- expressed as a
  # module contributing to `config.assertions` from `config.jobs`, the same
  # pattern any real NixOS module uses to validate one option against
  # another.
  noEmptyJobsModule =
    { config, ... }:
    {
      assertions = [
        {
          assertion = lib.all (job: job.steps != [ ]) (lib.attrValues config.jobs);
          message =
            let
              empty = lib.attrNames (lib.filterAttrs (_: job: job.steps == [ ]) config.jobs);
              who = if config.name == null then "unnamed workflow" else "workflow '${config.name}'";
            in
            "${who}: job(s) with no steps: ${lib.concatStringsSep ", " empty}";
        }
      ];
    };
  workflowModules = [
    assertionsModule
    workflowModule
    noEmptyJobsModule
  ];
in
{
  # The schema `evalWorkflow` evaluates against, for its option reference.
  inherit workflowModules;

  /**
    Check a workflow against the schema, and return it as a plain value.

    A key that a workflow does not declare is an evaluation error. A job and a
    step accept any key.

    # Inputs

    `on`
    : The events that start the workflow, such as `{ push = { }; }`

    `jobs`
    : Attribute set of jobs. A job takes GitHub's keys, and `ghanix`, which
      adds steps by name.

    `name`, `run-name`, `env`, `permissions`, `concurrency`
    : GitHub's keys of the same names. Default: absent from the result.

    # Type

    ```
    evalWorkflow :: AttrSet -> AttrSet
    ```
  */
  evalWorkflow =
    {
      on,
      jobs,
      name ? null,
      run-name ? null,
      env ? null,
      permissions ? null,
      concurrency ? null,
    }:
    let
      evaluated = lib.evalModules {
        modules = workflowModules ++ [
          {
            inherit
              name
              run-name
              on
              jobs
              env
              permissions
              concurrency
              ;
          }
        ];
      };
      cfg = evaluated.config;
    in
    lib.asserts.checkAssertWarn cfg.assertions cfg.warnings (
      {
        inherit (cfg) on;
      }
      // lib.optionalAttrs (cfg.name != null) { inherit (cfg) name; }
      // lib.optionalAttrs (cfg.run-name != null) { inherit (cfg) run-name; }
      // lib.optionalAttrs (cfg.env != null) { inherit (cfg) env; }
      // lib.optionalAttrs (cfg.permissions != null) { inherit (cfg) permissions; }
      // lib.optionalAttrs (cfg.concurrency != null) { inherit (cfg) concurrency; }
      // {
        /*
          `ghanix` is this schema's own, and GitHub has never heard of it.

          A job is freeform, so every other key it carries is rendered
          verbatim -- which is the point, and which is also why this line
          matters. A key GitHub does not know makes it refuse to load the
          whole workflow, and no check here would catch that: a render gate
          compares the file against this evaluation, so both sides would
          agree on a file that no runner will read. The failure arrives as
          every job of the repository disappearing.

          One key, and one line. That is why everything a job asks for by
          name lives under it.
        */
        jobs = stripNulls (lib.mapAttrs (_: job: removeAttrs job [ "ghanix" ]) cfg.jobs);
      }
    );
}
