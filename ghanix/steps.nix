# Minimal function+attrset library of GitHub Actions step constructors.
# Workflow- and job-level shape (defaults, option types, merging) is handled
# by schema.nix's lib.evalModules-based schema; this file only builds the
# plain step/list values that get fed into it.
{ lib }:
rec {
  /**
    A step or a job with an `if`. `null` leaves it as it is.

    `if` is a Nix keyword, so a function cannot take an argument of that name.

    # Example

    ```nix
    withCond "github.ref == 'refs/heads/main'" { run = "./deploy"; }
    => { "if" = "github.ref == 'refs/heads/main'"; run = "./deploy"; }
    ```
  */
  withCond = cond: attrs: if cond == null then attrs else attrs // { "if" = cond; };

  # `schema.nix` gives the reason a step carries its own cap beside the cap of
  # the job.
  /**
    A step or a job with a time limit in minutes.

    # Example

    ```nix
    withTimeout 20 { run = "nix build"; }
    => { run = "nix build"; timeout-minutes = 20; }
    ```
  */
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
        # The disk goes away with the job. pynixd syncs each path it adds while this is on, and an
        # evaluation adds thousands: 5033 took 34 s with it and 19 s without (nixidae/nixidae#2277).
        fsync-metadata = false;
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

  /**
    nix.conf settings that read from cachix caches: `settings` for `installPynixd` and `installNix`.

    They go into `/etc/nix/nix.conf`, which the daemon reads. A list in the user's own nix.conf, as
    `cachix use` writes it, goes to the daemon with each command and replaces that one.

    # Inputs

    `keys`
    : The public key of each cache, by its cachix name

    `settings`
    : The other settings. Its own `extra-substituters` and `extra-trusted-public-keys` stay.

    # Example

    ```nix
    withCachixCaches { my-cache = "my-cache.cachix.org-1:..."; } { max-jobs = 4; }
    => {
      extra-substituters = [ "https://my-cache.cachix.org" ];
      extra-trusted-public-keys = [ "my-cache.cachix.org-1:..." ];
      max-jobs = 4;
    }
    ```
  */
  withCachixCaches =
    keys: settings:
    settings
    // {
      extra-substituters =
        lib.toList (settings.extra-substituters or [ ])
        ++ map (name: "https://${name}.cachix.org") (lib.attrNames keys);
      extra-trusted-public-keys =
        lib.toList (settings.extra-trusted-public-keys or [ ]) ++ lib.attrValues keys;
    };

  # Each constructor below carries a default cap, because each one wraps a
  # known action whose work does not change with the project that calls it: a
  # checkout, an install of Nix, a read or a write of one artifact. Each
  # default is generous against the measured time, because the cap is there to
  # catch a step that stopped and not a step that is slow. A caller that knows
  # better passes `timeoutMinutes`.
  steps = {
    /**
      Check the repository out with `actions/checkout`.

      # Inputs

      `ref`
      : Ref to check out. Default: the ref that started the run.

      `fetchDepth`
      : Number of commits to fetch. `0` fetches the whole history. Default: one
        commit, so a job that reads a range of commits sets this.

      `timeoutMinutes`
      : Cap on the step in minutes (default `10`)

      # Example

      ```nix
      steps.checkout { fetchDepth = 0; }
      ```
    */
    checkout =
      {
        ref ? null,
        fetchDepth ? null,
        timeoutMinutes ? 10,
      }:
      {
        uses = "actions/checkout@f548e57e544e1ff5a4c46bf1e1b8685f8e4a348a"; # main
        timeout-minutes = timeoutMinutes;
      }
      // lib.optionalAttrs (ref != null || fetchDepth != null) {
        "with" =
          lib.optionalAttrs (ref != null) { inherit ref; }
          // lib.optionalAttrs (fetchDepth != null) { fetch-depth = fetchDepth; };
      };

    # `extra-system-features` keeps the defaults that Nix detects, `kvm` among
    # them, which an ARM runner must not claim. nixidae/nixidae#386 has the
    # measurement behind `access-tokens`.
    /**
      Install Nix with `cachix/install-nix-action`.

      The installed Nix gets the job's `github.token` in `access-tokens`. Without a
      token, GitHub allows 60 calls in an hour for one address, and the runners
      share their addresses.

      # Inputs

      `experimentalFeatures`
      : Features that the installed Nix allows (default `nix-command` and `flakes`)

      `settings`
      : More nix.conf keys, as an attribute set. A list joins on spaces. A key here
        replaces the default for that key. The daemon ignores a substituter that a
        user who is not trusted asks for, so a project with a cache of its own names
        the cache, its public key and `trusted-users` here.

      `version`
      : Nix version to install, such as `"2.34.8"`. Default: what the action
        installs.

      `uidRange`
      : Offer the `uid-range` system feature (default `false`). A build that asks
        for it runs as root with 65536 ids and a cgroup of its own, which systemd in
        a container needs.

      `devNet`
      : Put `/dev/net` in the sandbox of every build, so that a build can make tap
        devices (default `false`)

      `timeoutMinutes`
      : Cap on the step in minutes (default `15`)

      # Example

      ```nix
      steps.installNix {
        settings.trusted-users = [ "root" "runner" ];
      }
      ```
    */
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
        uses = "cachix/install-nix-action@6318fe6cd5deb648d66c8525c509e1bf68284989"; # master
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

    /**
      Install pynixd as the only Nix daemon of the machine.

      The tarball unpacks into `/nix`. Its installer starts pynixd under systemd, or
      under launchd on macOS, with no nix-daemon. The runner's user is a trusted
      user, and `nix` is on PATH for every later step.

      # Inputs

      `tarball`
      : Directory or URL that holds `pynixd-<machine>-linux.tar.zst`, or
        `pynixd-aarch64-darwin.tar.xz` for macOS. curl reads it, so a local
        directory is a `file://` URL.

      `experimentalFeatures`, `settings`, `uidRange`, `devNet`
      : As for `installNix`. The installer writes its own build-user lines after
        these, so `experimentalFeatures` cannot turn those off.

      `ghaCache`
      : Use the GitHub Actions cache as a store (default `false`). The step
        `ghaCacheCredentials` comes before this one.

      `recordBuilt`
      : Note each path that pynixd builds (default `false`), for the step `pushBuilt`

      `macosVolume`
      : Format of the volume for `/nix` on macOS: `"case-insensitive"` (default) or
        `"case-sensitive"`

      `timeoutMinutes`
      : Cap on the step in minutes (default `10`)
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
        recordBuilt ? false,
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
          printf '%s' "$PYNIXD_NIX_CONF" | sudo /nix/.pynixd/install --trusted-user "$USER" --extra-conf /dev/stdin${lib.optionalString recordBuilt " --record-built"}${lib.optionalString ghaCache " --gha-cache \"$RUNNER_TEMP/pynixd-gha-cache.json\""}
          echo /nix/var/nix/profiles/default/bin >> "$GITHUB_PATH"
        ''
        + lib.optionalString ghaCache ''
          rm "$RUNNER_TEMP/pynixd-gha-cache.json"
        '';
      };

    /**
      Hand the job's GitHub Actions cache token to pynixd. This is a step, not a
      function.

      The runner gives the token to an action and to no `run:` step. This action
      writes it to a file with mode 0600, which `installPynixd` moves to root's
      files. The token does not reach the environment of later steps.
    */
    ghaCacheCredentials = {
      name = "Hand the GitHub Actions cache token to pynixd";
      uses = "actions/github-script@3a2844b7e9c422d3c10d287c895573f7108da1b3"; # main
      timeout-minutes = 5;
      "with".script = lib.concatStringsSep "\n" [
        "const names = ['ACTIONS_RESULTS_URL', 'ACTIONS_RUNTIME_TOKEN', 'ACTIONS_CACHE_SERVICE_V2', 'ACTIONS_CACHE_MODE'];"
        "const env = Object.fromEntries(names.map((name) => [name, process.env[name] ?? '']));"
        "require('fs').writeFileSync(`\${process.env.RUNNER_TEMP}/pynixd-gha-cache.json`, JSON.stringify(env), { mode: 0o600 });"
      ];
    };

    /**
      Print what pynixd did, after a step that failed or a job that was cancelled:
      its state, then the end of its log. This is a step, not a function.

      A job that reaches its `timeout-minutes` counts as cancelled, so a build that
      hangs leaves this behind.
    */
    pynixdLog = {
      name = "What pynixd did";
      "if" = "failure() || cancelled()";
      timeout-minutes = 5;
      run = "timeout 60 pynixd state --socket /nix/var/nix/daemon-socket/socket || true; if [ \"$RUNNER_OS\" = macOS ]; then sudo tail -n 2000 /var/log/pynixd.log; else sudo journalctl -u pynixd.service --no-pager -n 2000; fi";
    };

    /**
      Wait until pynixd has uploaded every output that the job built to the GitHub
      Actions cache, and print what each cache did as JSON. This is a step, not a
      function.

      It is the last step of a job, because the runner and its upload queue go away
      together. It runs after a failed step too.
    */
    ghaCacheWait = {
      name = "Wait for pynixd's GitHub Actions cache uploads";
      "if" = "always()";
      timeout-minutes = 30;
      run = "pynixd gha-cache wait --socket /nix/var/nix/daemon-socket/socket";
    };

    /**
      Push each path that pynixd built in this job to a cachix cache. The token is the
      secret `CACHIX_AUTH_TOKEN`; a run without it pushes nothing.

      Without `paths`, `installPynixd` needs `recordBuilt = true`. This is one of the last steps of a
      job, and it runs after a failed step too. The program is nixpkgs' `cachix`, which
      comes from cache.nixos.org in this step.

      # Inputs

      `name`
      : Name of the cache (default `"nixidae"`, nixidae's own)

      `paths`
      : Store paths, or links such as `./result`, to push in place of what pynixd
        built. A path that a job got from the GitHub Actions cache was not built
        there, so a job that publishes a result names it.

      `pushFilter`
      : Regular expression of store paths that the step does not push

      `timeoutMinutes`
      : Cap on the step in minutes (default `30`)

      # Example

      ```nix
      steps.pushBuilt { name = "my-cache"; }
      ```
    */
    pushBuilt =
      {
        name ? "nixidae",
        paths ? [ ],
        pushFilter ? null,
        timeoutMinutes ? 30,
      }:
      {
        name = "Push what the job built to ${name}.cachix.org";
        "if" = "always()";
        timeout-minutes = timeoutMinutes;
        env.CACHIX_AUTH_TOKEN = "\${{ secrets.CACHIX_AUTH_TOKEN }}";
        run =
          "/nix/.pynixd/push ${lib.escapeShellArg name}"
          + lib.concatMapStrings (path: " ${lib.escapeShellArg path}") paths
          + lib.optionalString (pushFilter != null) " --exclude ${lib.escapeShellArg pushFilter}";
      };

    /**
      Use a cachix cache with `cachix/cachix-action`, and push what the job builds to it.
      The token is the secret `CACHIX_AUTH_TOKEN`. For a job on nix-daemon: with pynixd,
      `withCachixCaches` reads a cache and `pushBuilt` writes it.

      # Inputs

      `name`
      : Name of the cache (default `"nixidae"`, nixidae's own)

      `extraPullNames`
      : Names of more caches to read from (default `[ ]`)

      `useDaemon`
      : Push while the job builds (default `false`: push at the end of the job)

      `pushFilter`
      : Regular expression of store paths that the action does not push

      `skipPush`
      : `true` reads from the cache only

      `timeoutMinutes`
      : Cap on the step in minutes (default `15`)

      # Example

      ```nix
      steps.cachix { name = "my-cache"; }
      ```
    */
    cachix =
      {
        name ? "nixidae",
        extraPullNames ? [ ],
        timeoutMinutes ? 15,
        useDaemon ? false,
        pushFilter ? null,
        skipPush ? null,
      }:
      {
        uses = "cachix/cachix-action@db925c3132f7fabf33e4c53b1da69595cfb2405a"; # master
        timeout-minutes = timeoutMinutes;
        "with" = {
          inherit name useDaemon;
          authToken = "\${{ secrets.CACHIX_AUTH_TOKEN }}";
        }
        // lib.optionalAttrs (extraPullNames != [ ]) {
          extraPullNames = lib.concatStringsSep "," extraPullNames;
        }
        // lib.optionalAttrs (pushFilter != null) { inherit pushFilter; }
        // lib.optionalAttrs (skipPush != null) { inherit skipPush; };
      };

    # passt isolates itself with `unshare(CLONE_NEWUSER)` before it serves a
    # guest's uplink. Denied, it exits at startup, and the guest reports, minutes
    # later, a name that does not resolve.
    /**
      Let the runner open an unprivileged user namespace.

      Ubuntu's AppArmor policy denies one by default. The Nix sandbox needs one, and
      so does passt, which gives a vivarium guest its network. The step opens a
      namespace at the end, so a refusal fails here and not in a later test.

      # Inputs

      `timeoutMinutes`
      : Cap on the step in minutes (default `5`)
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

    # The configuration is the daemon's and not the machine's. A process that
    # opens a local store reads /etc/nix/nix.conf, and with the store there it
    # dialled the remote as the runner's user, with a key only root may read: 17
    # tests of pynixd failed that way, and 2 of easykubenix.
    #
    # `trusted=1` on the substituter: the remote store signs nothing, and Nix
    # then takes its paths unsigned (`substitution-goal.cc:116`).
    /**
      Build on, and substitute from, a remote store over `ssh-ng://`.

      It comes after `installNix`, because it restarts the daemon. A run without the
      secret, such as a pull request from a fork, skips the step and builds on the
      runner alone. So does a run that the store does not answer in a minute, with a
      warning on the run.

      # Inputs

      `uri`
      : The store, such as `"ssh-ng://nix@builder.example.org"`

      `hostKey`
      : The host's public key in base64, as `builders` in nix.conf takes it

      `secret`
      : Name of the GitHub secret that holds the private SSH key

      `actors`
      : GitHub users whose runs use the builder

      `systems`
      : Systems that it builds (default `[ "x86_64-linux" ]`)

      `maxJobs`
      : Builds at the same time (default `16`). pynixd does not read it: it sets the limit
        from the load of the builder.

      `speedFactor`
      : Preference over other builders (default `2`)

      `supportedFeatures`
      : System features that it offers (default none)

      `substituterPriority`
      : Priority as a substituter. A lower number comes first (default `50`, after
        cache.nixos.org with 40 and a cachix cache with 41).

      `daemon`
      : The daemon that the job installs, `"nix"` (default) or `"pynixd"`, as
        `nix.install.daemon`

      `enable`
      : Read by the option `ghanix.remoteBuilder` only. This function ignores
        it, so a caller can pass the same set to both.

      `timeoutMinutes`
      : Cap on the step in minutes (default `5`)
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
        substituterPriority ? 50,
        timeoutMinutes ? 5,
        # `nix.install.daemon`.
        daemon ? "nix",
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
        substituter = "extra-substituters = ${uri}?${storeParams}&trusted=1&priority=${toString substituterPriority}";
        address = builtins.match "ssh-ng://([^@]+)@([^:/]+)(:([0-9]+))?" uri;
        # pynixd reads no `builders` of nix.conf: a builder is one of its stores.
        store = {
          type = "ssh-subprocess";
          username = lib.elemAt address 0;
          host = lib.elemAt address 1;
          port = if lib.elemAt address 3 == null then 22 else lib.toInt (lib.elemAt address 3);
          client_keys = [ key ];
          host_public_key = hostKey;
          inherit systems;
          system_features = supportedFeatures;
          priority = speedFactor;
        };
        # A store that takes no build is a substituter. pynixd trusts a configured store's paths unsigned.
        substituterStore = store // {
          no_schedule = true;
          priority = substituterPriority;
        };
        forPynixd =
          if address == null then
            throw "ghanix: with daemon = \"pynixd\", remoteBuilder.uri is ssh-ng://USER@HOST or ssh-ng://USER@HOST:PORT, and not ${uri}"
          else
            ''
              jq --argjson stores ${
                lib.escapeShellArg (
                  builtins.toJSON {
                    builder = store;
                    builder-substituter = substituterStore;
                  }
                )
              } '.stores += ($stores | map_values(.host_public_key |= @base64d))' /etc/pynixd/pynixd.json > "$RUNNER_TEMP/pynixd.json"
              sudo cp "$RUNNER_TEMP/pynixd.json" /etc/pynixd/pynixd.json
              sudo systemctl restart pynixd.service
            '';
        forNixDaemon = ''
          sudo mkdir -p /etc/nix-daemon /etc/systemd/system/nix-daemon.service.d
          sudo tee /etc/nix-daemon/nix.conf <<'EOF'
          include /etc/nix/nix.conf
          builders = ${machine}
          builders-use-substitutes = true
          ${substituter}
          EOF
          printf '[Service]\nEnvironment=NIX_CONF_DIR=/etc/nix-daemon\n' | sudo tee /etc/systemd/system/nix-daemon.service.d/remote-builder.conf
          sudo systemctl daemon-reload
          sudo systemctl restart nix-daemon
        '';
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
          # As root, the user the daemon dials the remote as: the key is root's alone.
          if ! sudo timeout 60 "$(command -v nix)" store info --store '${uri}?${storeParams}'; then
            echo "::warning title=No remote builder::${uri} did not answer: building on the runner"
            exit 0
          fi
          ${if daemon == "pynixd" then forPynixd else forNixDaemon}'';
      };

    # A backend that asks for `accel=kvm` and never `accel=kvm:tcg` would fall
    # back to emulation in silence on an ARM runner.
    /**
      Let the runner's user open `/dev/kvm`, which QEMU needs.

      For x64 runners only: GitHub's ARM runners have no `/dev/kvm`.

      # Inputs

      `timeoutMinutes`
      : Cap on the step in minutes (default `5`)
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

    # Each `run:` step is a child of `Runner.Worker`, so raising that process's
    # limits raises them for every step it starts afterwards. `$PPID` is that
    # process, and the step prints its name. The last `prlimit` reads them back.
    #
    # `&&`, so a refusal fails the step here and not as ENFILE inside a guest an
    # hour later.
    /**
      Raise resource limits for every later step.

      # Inputs

      `values`
      : Attribute set of `prlimit` option names to values, such as
        `{ nofile = 1048576; }`

      `timeoutMinutes`
      : Cap on the step in minutes (default `5`)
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

    # `rm -f` gets a glob that matches nothing as a literal, and says nothing,
    # which `julia*` relies on.
    #
    # One line, and `;` between the commands. Nothing shellchecks a body in a Nix
    # string, so a consumer may refuse a longer one. The step runs before Nix is
    # installed, so it cannot come from a package. `;` and not `&&`, so a prune
    # that fails still leaves the second `df` to report the number.
    /**
      Delete what a Linux runner's image ships and a Nix job does not use, and prune
      its docker store. A runner starts with about 25 GiB free.

      The step prints `df` before and after. It does nothing on macOS.

      # Inputs

      `timeoutMinutes`
      : Cap on the step in minutes (default `10`)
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

    /**
      Check that every path in the closure of `./result` has the content that its
      hash names.

      # Inputs

      `name`
      : Name of the step

      `timeoutMinutes`
      : Cap on the step in minutes (default `15`)
    */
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

    /**
      Upload a file or a directory as an artifact of the run.

      # Inputs

      `artifactName`
      : Name of the artifact

      `path`
      : What to upload

      `name`
      : Name of the step

      `cond`
      : The step's `if`. Default: `!cancelled()`, so a failed job keeps its
        evidence.

      `timeoutMinutes`
      : Cap on the step in minutes (default `15`)
    */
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
          uses = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"; # main
          timeout-minutes = timeoutMinutes;
          "with" = {
            name = artifactName;
            inherit path;
          };
        }
      );

    /**
      Copy a built documentation tree to `public/`, for `uploadPages`.

      The action needs a tree that it can write, and a store path is read-only.

      # Inputs

      `path`
      : The built tree (default `"result"`)

      `timeoutMinutes`
      : Cap on the step in minutes (default `5`)

      # Example

      The three steps that publish a site:

      ```nix
      jobs.docs = {
        permissions = { pages = "write"; id-token = "write"; };
        environment.name = "github-pages";
        steps = [
          { run = "nix build --file . docs"; }
          (steps.preparePages { })
          (steps.uploadPages { })
          (steps.deployPages { })
        ];
      };
      ```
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

    /**
      Upload `public/` as the artifact that GitHub Pages deploys.

      # Inputs

      `timeoutMinutes`
      : Cap on the step in minutes (default `10`)
    */
    uploadPages =
      {
        timeoutMinutes ? 10,
      }:
      {
        uses = "actions/upload-pages-artifact@184611a949513b20f61dfa428290541c8711cfdf"; # main
        timeout-minutes = timeoutMinutes;
        "with".path = "public";
      };

    /**
      Deploy the uploaded artifact to GitHub Pages.

      The job needs `permissions.pages = "write"`, `permissions.id-token = "write"`
      and the environment `github-pages`.

      # Inputs

      `id`
      : The step's id. Its output `page_url` holds the address (default
        `"deployment"`).

      `timeoutMinutes`
      : Cap on the step in minutes (default `10`)
    */
    deployPages =
      {
        id ? "deployment",
        timeoutMinutes ? 10,
      }:
      {
        inherit id;
        name = "Deploy to GitHub Pages";
        uses = "actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346"; # main
        timeout-minutes = timeoutMinutes;
      };

    /**
      Download an artifact that an earlier job of the run uploaded.

      # Inputs

      `artifactName`
      : Name of the artifact

      `path`
      : Where to put it. Default: the working directory.

      `timeoutMinutes`
      : Cap on the step in minutes (default `10`)
    */
    downloadArtifact =
      {
        artifactName,
        path ? null,
        timeoutMinutes ? 10,
      }:
      {
        uses = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"; # main
        timeout-minutes = timeoutMinutes;
        "with" = {
          name = artifactName;
        }
        // lib.optionalAttrs (path != null) { inherit path; };
      };
  };
}
