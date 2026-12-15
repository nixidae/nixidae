# Minimal function+attrset library of GitHub Actions step constructors.
# Workflow- and job-level shape (defaults, option types, merging) is handled
# by schema.nix's lib.evalModules-based schema; this file only builds the
# plain step/list values that get fed into it.
{ lib }:
rec {
  # `if` is a Nix keyword, so it can't be a formal-argument name -- callers
  # pass the condition as `cond` and this helper renders it under the
  # literal (quoted) attribute name "if". Works for both step attrs and
  # job attrs.
  withCond = cond: attrs: if cond == null then attrs else attrs // { "if" = cond; };

  # Put a cap on one step. `schema.nix` gives the reason a step carries its
  # own cap beside the cap of the job.
  withTimeout = minutes: attrs: attrs // { timeout-minutes = minutes; };

  # What a runner image ships that a Nix job never uses -- the toolchains
  # and the browsers both, as `jlumbroso/free-disk-space` lists them.
  #
  # No option to keep any of it. A job here builds Nix derivations; it does
  # not drive a browser or run dotnet, and a knob nobody would turn is a
  # knob that only makes this harder to read.
  #
  # **Every entry is something the image ships and nothing writes again.**
  # That is the test for adding one. A directory an action writes to at run
  # time belongs to the job, not to the image, and deleting it breaks the
  # action rather than freeing anything.
  removable = [
    "/usr/lib/jvm"
    "/usr/share/dotnet"
    "/usr/share/swift"
    "/usr/local/.ghcup"
    "/usr/local/julia*"
    "/usr/local/lib/android"
    "/opt/az"
    "/usr/local/share/powershell"
    # `/opt/hostedtoolcache` is **not** on this list, and must not go on it.
    # It is not a preinstalled toolchain: it is where a `setup-*` action puts
    # what it installs, at run time, and an action that finds it missing
    # fails. Measured in nixkube run 35438755142 -- `Cache directory
    # '/opt/hostedtoolcache' does not exist`, and both kind jobs died at
    # "Create Kind cluster".
    "/usr/local/share/chromium"
    "/opt/microsoft"
    "/opt/google"
    "/usr/lib/firefox"
  ];

  # An attrset of nix.conf settings as the lines `extra_nix_config` wants.
  # A list joins on spaces, which is how nix.conf spells every plural
  # setting it has; a bool is `true`/`false` and never `1`/`0`.
  nixConf =
    settings:
    lib.concatStrings (
      lib.mapAttrsToList (
        key: value:
        let
          rendered =
            if builtins.isList value then
              lib.concatStringsSep " " value
            else if builtins.isBool value then
              lib.boolToString value
            else
              toString value;
        in
        "${key} = ${rendered}\n"
      ) settings
    );

  # The nix.conf lines a job's install options name, for `installNix` and
  # `installPynixd` alike.
  installedConf =
    {
      experimentalFeatures,
      settings,
      uidRange,
      devNet,
    }:
    nixConf (
      {
        experimental-features =
          experimentalFeatures
          ++ lib.optionals uidRange [
            "auto-allocate-uids"
            "cgroups"
          ];
        access-tokens = "github.com=\${{ github.token }}";
      }
      // lib.optionalAttrs uidRange {
        auto-allocate-uids = true;
        use-cgroups = true;
        extra-system-features = [ "uid-range" ];
      }
      // lib.optionalAttrs devNet {
        extra-sandbox-paths = [ "/dev/net" ];
      }
      // settings
    );

  # Each constructor below carries a default cap, because each one wraps a
  # known action whose work does not change with the project that calls it: a
  # checkout, an install of Nix, a read or a write of one artifact. Each
  # default is generous against the measured time, because the cap is there to
  # catch a step that stopped and not a step that is slow. A caller that knows
  # better passes `timeoutMinutes`.
  steps = {
    # `fetchDepth = 0` fetches the whole history. The default checkout is a
    # single commit, so a job that reads a range of commits needs this.
    checkout =
      {
        ref ? null,
        fetchDepth ? null,
        timeoutMinutes ? 10,
      }:
      {
        uses = "actions/checkout@main";
        timeout-minutes = timeoutMinutes;
      }
      // lib.optionalAttrs (ref != null || fetchDepth != null) {
        "with" =
          lib.optionalAttrs (ref != null) { inherit ref; }
          // lib.optionalAttrs (fetchDepth != null) { fetch-depth = fetchDepth; };
      };

    # `experimentalFeatures` names what the *installed* Nix has to allow.
    #
    # A job that makes its own daemon does not need this: `_start_daemon` in
    # `nanopynix_testing.nix_environment` pins the features on the command
    # line, on purpose, so that daemon does not read the host at all. A job
    # that runs against the daemon of the machine has no such seam, and the
    # installer writes `nix-command flakes` and nothing else.
    #
    # `settings` is everything else the installed Nix should hold, as
    # nix.conf keys. Substituters, public keys and `trusted-users` belong
    # there: a daemon ignores a substituter that a non-trusted user asks
    # for, so a project with a cache of its own needs both. A key named
    # there replaces the default for that key.
    #
    # `access-tokens` is a default because the limit it lifts is shared.
    # Anonymous api.github.com allows 60 calls an hour per IP, and GitHub's
    # runners share one NAT pool, so strangers spend that budget too. The
    # token makes it 1000 an hour per repository. Every `github:` input a
    # job resolves costs a call, and a fresh runner starts with an empty
    # tarball cache, so a wide matrix reaches 60 on its own. See nanopynix
    # issue #301.
    #
    # `github.token` is minted per job by GitHub and expires with the job.
    # It is not `secrets.GITHUB_TOKEN` wiring anyone configures, and a
    # fork's pull request gets one too.
    #
    # `uidRange` lets a derivation ask for the `uid-range` system feature:
    # the build runs as root with 65536 ids and a cgroup of its own, which
    # systemd as PID 1 in a container needs (nixpkgs' nspawn tests,
    # user-mode-nixos' container guests). The feature goes in
    # `extra-system-features`, so the runner keeps the defaults Nix
    # detects -- `kvm` among them, which an ARM runner must not claim.
    #
    # `devNet` puts /dev/net in every build's sandbox, as nixpkgs' `devnet`
    # feature asks: a build can then make tap devices, which a container
    # guest's uplink and LAN are.
    installNix =
      {
        timeoutMinutes ? 15,
        experimentalFeatures ? [
          "nix-command"
          "flakes"
        ],
        settings ? { },
        version ? null,
        uidRange ? false,
        devNet ? false,
      }:
      {
        uses = "cachix/install-nix-action@master";
        timeout-minutes = timeoutMinutes;
        "with" = {
          extra_nix_config = installedConf {
            inherit
              experimentalFeatures
              settings
              uidRange
              devNet
              ;
          };
        }
        // lib.optionalAttrs (version != null) {
          # The action takes an installer URL and not a version, and this is
          # the URL it fetches for its own default. A project names a version
          # when its tests assume one Nix on the machine -- the schema's
          # `nix.install.version` says what that cost when it was not named.
          install_url = "https://releases.nixos.org/nix/nix-${version}/install";
        };
      };

    /*
      Install pynixd as the machine's only Nix daemon: nixidae/nixidae#1365.

      `tarball` is the directory that holds `pynixd-<system>.tar.zst`
      (`.tar.xz` on darwin), a URL
      that curl reads (`file://` too). The tarball unpacks into /nix, and
      its installer starts pynixd under systemd, or launchd on macOS, with
      no nix-daemon. The
      runner user is a trusted user, and the profile's `bin` goes on PATH
      for every later step.

      The other arguments mean what they mean to `installNix`, and become
      the same nix.conf lines. The installer writes its own build-user
      lines after them, so `experimentalFeatures` cannot turn those off.
    */
    installPynixd =
      {
        tarball,
        timeoutMinutes ? 10,
        experimentalFeatures ? [
          "nix-command"
          "flakes"
        ],
        settings ? { },
        uidRange ? false,
        devNet ? false,
        ghaCache ? false,
        # `nix.install.macosVolume`.
        macosVolume ? "case-insensitive",
      }:
      {
        name = "Install pynixd as the Nix daemon";
        timeout-minutes = timeoutMinutes;
        # `bash` and not the default `bash -e`: GitHub then adds `pipefail`, and
        # a failed download fails the step instead of feeding tar nothing.
        shell = "bash";
        env = {
          PYNIXD_TARBALL = tarball;
          PYNIXD_MACOS_VOLUME = macosVolume;
          PYNIXD_NIX_CONF = installedConf {
            inherit
              experimentalFeatures
              settings
              uidRange
              devNet
              ;
          };
        };
        /*
          On macOS the root volume is read only, so /nix is an APFS volume,
          made as Nix's `create-darwin-volume.sh` makes it: `synthetic.conf`
          names the mount point, `apfs.util -t` creates it without a reboot
          (and can exit non-zero when it did), and `enableOwnership` makes the
          volume keep the owners that build users need. The installer is in
          the tarball, so this step makes the volume before the unpack.
          The darwin tarball is xz, which macOS's own tar reads; the Linux one
          is zstd. `macosVolume` names the format, `diskutil`'s personality: `APFS`
          or `Case-sensitive APFS`. A /nix that exists stays as it is.
        */
        run = ''
          if [ "$RUNNER_OS" = macOS ]; then
            tarball=pynixd-aarch64-darwin.tar.xz unpack="tar -x"
            case "$PYNIXD_MACOS_VOLUME" in
              case-insensitive) format=APFS ;;
              case-sensitive) format="Case-sensitive APFS" ;;
              *) echo "nix.install.macosVolume is '$PYNIXD_MACOS_VOLUME'; it takes case-insensitive or case-sensitive" >&2; exit 1 ;;
            esac
            if [ ! -d /nix ]; then
              printf 'nix\n' | sudo tee -a /etc/synthetic.conf > /dev/null
              sudo /System/Library/Filesystems/apfs.fs/Contents/Resources/apfs.util -t || test -d /nix
              sudo diskutil apfs addVolume "$(diskutil info -plist / | plutil -extract ParentWholeDisk raw -)" "$format" Nix -mountpoint /nix
              sudo diskutil enableOwnership /nix
            fi
          else
            tarball=pynixd-$(uname -m)-linux.tar.zst unpack="tar --zstd -x"
          fi
          # bsdtar finds the compression in a pipe; GNU tar finds it only in a regular file.
          curl --fail --silent --show-error --location "$PYNIXD_TARBALL/$tarball" | sudo $unpack -C /
          printf '%s' "$PYNIXD_NIX_CONF" | sudo /nix/.pynixd/install --trusted-user "$USER" --extra-conf /dev/stdin${lib.optionalString ghaCache " --gha-cache \"$RUNNER_TEMP/pynixd-gha-cache.json\""}
          echo /nix/var/nix/profiles/default/bin >> "$GITHUB_PATH"
        ''
        + lib.optionalString ghaCache ''
          rm "$RUNNER_TEMP/pynixd-gha-cache.json"
        '';
      };

    /*
      Hand the job's GitHub Actions cache token to pynixd: nixidae/nixidae#1377.

      The runner gives `ACTIONS_RUNTIME_TOKEN` and `ACTIONS_RESULTS_URL` to
      an action's process and to no `run:` step, so a script action writes
      them to a 0600 file that `installPynixd` moves to root's. Not
      `core.exportVariable`: that puts the token in every later step's
      environment.
    */
    ghaCacheCredentials = {
      name = "Hand the GitHub Actions cache token to pynixd";
      uses = "actions/github-script@main";
      "with".script = lib.concatStringsSep "\n" [
        "const names = ['ACTIONS_RESULTS_URL', 'ACTIONS_RUNTIME_TOKEN', 'ACTIONS_CACHE_SERVICE_V2', 'ACTIONS_CACHE_MODE'];"
        "const env = Object.fromEntries(names.map((name) => [name, process.env[name] ?? '']));"
        "require('fs').writeFileSync(`\${process.env.RUNNER_TEMP}/pynixd-gha-cache.json`, JSON.stringify(env), { mode: 0o600 });"
      ];
    };

    /*
      Wait until pynixd has uploaded every output the job built to the
      GitHub Actions cache. The runner goes away with the job, and the
      queue with it. Runs after a failed step too: what did build is worth
      keeping. Prints what each cache did as JSON.
    */
    ghaCacheWait = {
      name = "Wait for pynixd's GitHub Actions cache uploads";
      "if" = "always()";
      timeout-minutes = 30;
      run = "pynixd gha-cache wait --socket /nix/var/nix/daemon-socket/socket";
    };

    cachix =
      {
        name ? "lillecarl",
        timeoutMinutes ? 15,
        useDaemon ? false,
        pushFilter ? null,
        skipPush ? null,
      }:
      {
        uses = "cachix/cachix-action@master";
        timeout-minutes = timeoutMinutes;
        "with" = {
          inherit name useDaemon;
          authToken = "\${{ secrets.CACHIX_AUTH_TOKEN }}";
        }
        // lib.optionalAttrs (pushFilter != null) { inherit pushFilter; }
        // lib.optionalAttrs (skipPush != null) { inherit skipPush; };
      };

    /*
      Let the runner open an unprivileged user namespace.

      Ubuntu's AppArmor policy denies one by default, and two things here
      need it. The Nix sandbox is the obvious one. passt is the other: it
      isolates itself with `unshare(CLONE_NEWUSER)` before it serves a
      guest's uplink, so on a runner it exits at startup and every guest
      boots with no network -- reported, minutes later, as a name that
      would not resolve.

      The `unshare` proves the sysctls took, here rather than in the first
      test that needs them.

      A `run` body rather than an action, and this file used to hold a
      comment saying such a body did not belong here. It was right about
      the risk and wrong about the cost: the alternative was the same four
      lines written out in three repositories, which is how one of them
      came to be missing.
    */
    userNamespaces =
      {
        timeoutMinutes ? 5,
      }:
      {
        name = "Allow the unprivileged user namespaces Nix and passt need";
        timeout-minutes = timeoutMinutes;
        run = lib.concatStringsSep "; " [
          "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0"
          "sudo sysctl -w kernel.unprivileged_userns_clone=1"
          "unshare --user --map-root-user --mount --pid --fork --mount-proc true"
        ];
      };

    /*
      Build on, and substitute from, a remote store over `ssh-ng://`.

      After `installNix`, because it restarts the daemon the installer
      started. The key is a secret, and a run without it -- a fork's pull
      request, an actor not in `actors` -- skips the step and builds on the
      runner alone.

      **The daemon's configuration, and not the machine's.** A process that
      opens a local store of its own reads /etc/nix/nix.conf, and with the
      builder there it dialled the remote as the runner user, with a key
      only root may read: 17 tests of pynixd failed that way. The daemon
      reads a `nix.conf` of its own, which includes the machine's.

      `trusted=1` on the substituter: the remote store signs nothing, and
      Nix then takes its paths unsigned (`substitution-goal.cc:116`).
    */
    remoteBuilder =
      {
        uri,
        hostKey,
        secret,
        actors,
        systems ? [ "x86_64-linux" ],
        maxJobs ? 16,
        speedFactor ? 2,
        supportedFeatures ? [ ],
        substituterPriority ? 2,
        timeoutMinutes ? 5,
        # The schema's switch, so a caller passes the same set to either.
        enable ? true,
      }:
      let
        key = "/etc/nix/remote-builder-key";
        storeParams = "ssh-key=${key}&base64-ssh-public-host-key=${hostKey}";
        machine = lib.concatStringsSep " " [
          uri
          (lib.concatStringsSep "," systems)
          key
          (toString maxJobs)
          (toString speedFactor)
          (if supportedFeatures == [ ] then "-" else lib.concatStringsSep "," supportedFeatures)
          "-"
          hostKey
        ];
      in
      {
        name = "Build and substitute on ${uri}";
        # Linux only: the step restarts the daemon through systemd.
        "if" = "runner.os == 'Linux' && contains(fromJSON('${builtins.toJSON actors}'), github.actor)";
        timeout-minutes = timeoutMinutes;
        env.REMOTE_BUILDER_KEY = "\${{ secrets.${secret} }}";
        run = ''
          if [ -z "$REMOTE_BUILDER_KEY" ]; then echo "no ${secret}: building on the runner"; exit 0; fi
          printf '%s\n' "$REMOTE_BUILDER_KEY" | sudo install -m 0600 /dev/stdin ${key}
          sudo mkdir -p /etc/nix-daemon /etc/systemd/system/nix-daemon.service.d
          sudo tee /etc/nix-daemon/nix.conf <<'EOF'
          include /etc/nix/nix.conf
          builders = ${machine}
          builders-use-substitutes = true
          extra-substituters = ${uri}?${storeParams}&trusted=1&priority=${toString substituterPriority}
          EOF
          printf '[Service]\nEnvironment=NIX_CONF_DIR=/etc/nix-daemon\n' | sudo tee /etc/systemd/system/nix-daemon.service.d/remote-builder.conf
          sudo systemctl daemon-reload
          sudo systemctl restart nix-daemon
          # As root, the user the daemon dials the remote as: the key is root's alone.
          sudo "$(command -v nix)" store info --store '${uri}?${storeParams}'
        '';
      };

    /*
      Let the runner user open /dev/kvm.

      The device is there on an x64 runner and the user is not in the `kvm`
      group, so without this QEMU exits with "Could not access KVM kernel
      module: Permission denied".

      x64 only. GitHub's ARM runners have no /dev/kvm at all, and a backend
      that asks for `accel=kvm` and never `accel=kvm:tcg` would otherwise
      fall back to emulation in silence -- a one-minute test becoming a
      timeout nobody can explain.
    */
    openKvm =
      {
        timeoutMinutes ? 5,
      }:
      {
        name = "Let the runner user open /dev/kvm";
        timeout-minutes = timeoutMinutes;
        run = lib.concatStringsSep "; " [
          "echo 'KERNEL==\"kvm\", GROUP=\"kvm\", MODE=\"0666\", OPTIONS+=\"static_node=kvm\"' | sudo tee /etc/udev/rules.d/99-kvm4all.rules"
          "sudo udevadm control --reload-rules"
          "sudo udevadm trigger --name-match=kvm"
          "ls -l /dev/kvm"
        ];
      };

    /*
      Raise resource limits for every later step.

      Each `run:` step is a child of `Runner.Worker`, so raising that
      process's limits raises them for every step it starts afterwards.
      `$PPID` is that process, and the step prints its name, so a log shows
      which process got the limits. The last `prlimit` reads them back.

      `&&`, so a refusal fails the step here rather than as ENFILE inside a
      guest an hour later.
    */
    limits =
      {
        values,
        timeoutMinutes ? 5,
      }:
      let
        flags = lib.concatStringsSep " " (
          lib.mapAttrsToList (name: value: "--${name}=${toString value}:${toString value}") values
        );
        names = lib.concatMapStringsSep " " (name: "--${name}") (lib.attrNames values);
      in
      {
        name = "Raise resource limits for the steps after this one";
        timeout-minutes = timeoutMinutes;
        run = lib.concatStringsSep " && " [
          "ps -o pid=,comm= -p \"$PPID\""
          "sudo prlimit --pid \"$PPID\" ${flags}"
          "prlimit --pid \"$PPID\" ${names}"
        ];
      };

    /*
      A runner starts with about 25 GiB free, and a large closure does not
      fit beside toolchains no job here uses.

      `docker system prune` as well: the image ships a populated docker
      store, and a job that never runs a container is still paying for it.

      `df` on both sides, because the number is the only thing that says
      whether this is still worth a step.

      A glob that matches nothing is passed to `rm` literally, and `-f`
      makes that silent -- which is what `julia*` relies on.

      **One line, and `;` between the commands.** A consumer may hold a
      generated workflow to the rule that a `run:` body is one line, because
      nothing shellchecks a body that lives in a Nix string -- nanopynix
      states it in `tests/meta/test_ci_step_policy.py`. The step that puts a
      body in a package cannot serve here: this one makes room *for* Nix, so
      it runs before Nix is installed. `;` and not `&&`, so a prune that
      fails still leaves the second `df` to report the number.
    */
    freeDiskSpace =
      {
        timeoutMinutes ? 10,
      }:
      {
        name = "Make room on the runner";
        timeout-minutes = timeoutMinutes;
        # **Linux only.** Every path below is a Linux path and `docker` is on
        # no macOS runner, so on one of those the step can only fail -- and it
        # does, at `docker: command not found`, because the shell runs with
        # `-e`. An expression belongs in `if:`; the rule about a `run:` body
        # does not reach here.
        "if" = "runner.os == 'Linux'";
        # The step reads nothing of the tree, and a job may run it before the
        # checkout. A workflow-wide `working-directory` names a directory that
        # does not exist yet then, and the runner fails the step before bash
        # starts.
        working-directory = "/";
        run = lib.concatStringsSep "; " [
          "df -h /"
          "sudo rm -rf ${lib.concatStringsSep " " removable}"
          "docker system prune --all --force"
          "docker builder prune --all --force"
          "df -h /"
        ];
      };

    verifyClosure =
      {
        name,
        timeoutMinutes ? 15,
      }:
      {
        inherit name;
        timeout-minutes = timeoutMinutes;
        run = ''nix store verify --recursive --no-trust "$(readlink -f result)"'';
      };

    uploadArtifact =
      {
        name ? null,
        artifactName,
        path,
        cond ? "\${{ !cancelled() }}",
        timeoutMinutes ? 15,
      }:
      withCond cond (
        lib.optionalAttrs (name != null) { inherit name; }
        // {
          uses = "actions/upload-artifact@main";
          timeout-minutes = timeoutMinutes;
          "with" = {
            name = artifactName;
            inherit path;
          };
        }
      );

    /*
      Publish a built documentation tree to GitHub Pages.

      Three steps, because the middle one is an action that reads a
      directory and a store path is not one it can read: everything under
      /nix/store is read-only, and `actions/upload-pages-artifact` needs to
      walk and tar a tree it can open. `--no-preserve=mode,ownership` is
      what makes the copy writable.

      Both repositories that publish docs had these three written out, with
      the actions pinned at different versions -- `@v3` and `@v4` in one,
      `@main` in the other. `@main` here, which is what every other action
      this file names uses.
    */
    preparePages =
      {
        path ? "result",
        timeoutMinutes ? 5,
      }:
      {
        name = "Prepare the Pages artifact";
        timeout-minutes = timeoutMinutes;
        run = lib.concatStringsSep "; " [
          "mkdir -p public"
          "cp -r --no-preserve=mode,ownership ${path}/. public/"
        ];
      };

    uploadPages =
      {
        timeoutMinutes ? 10,
      }:
      {
        uses = "actions/upload-pages-artifact@main";
        timeout-minutes = timeoutMinutes;
        "with".path = "public";
      };

    # Needs `permissions.pages = "write"` and `id-token = "write"` on the
    # job, and an `environment` naming github-pages. Those are job-level and
    # stay with the caller.
    deployPages =
      {
        id ? "deployment",
        timeoutMinutes ? 10,
      }:
      {
        inherit id;
        name = "Deploy to GitHub Pages";
        uses = "actions/deploy-pages@main";
        timeout-minutes = timeoutMinutes;
      };

    downloadArtifact =
      {
        artifactName,
        path ? null,
        timeoutMinutes ? 10,
      }:
      {
        uses = "actions/download-artifact@main";
        timeout-minutes = timeoutMinutes;
        "with" = {
          name = artifactName;
        }
        // lib.optionalAttrs (path != null) { inherit path; };
      };
  };
}
