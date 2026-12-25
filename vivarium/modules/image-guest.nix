# A guest that boots another distribution's cloud image instead of
# NixOS, under UML's kernel.
#
# The node is still a NixOS evaluation, for the options every guest has
# (memory, interfaces, forwards). Its system is never built: the spec
# names the image, a cloud-init seed, and the package the agent comes
# from.
#
# The seed's bootcmd mounts the host's store and the artifacts over
# hostfs, then starts the same agent and journal stream a NixOS guest
# runs, from the store. cloud-init runs it in its first stage, before
# the network.
{
  config,
  lib,
  pkgs,
  hostPkgs,
  ...
}:
let
  cfg = config.vivarium.image;
  inherit (lib) mkOption types;
  tools = import ./tools.nix {
    pkgs = hostPkgs;
    inherit lib;
  };

  agent = config.system.build.vivariumAgentPackage;

  # What the guest's store view holds: the agent and its units. With a
  # writable store also every `extraRoots` path, as a NixOS guest has
  # them, and the Nix that registers a path after boot. A read-only view
  # leaves them out, for `add_closure` to bring in.
  roots = [
    agent
    units
  ]
  ++ lib.optionals cfg.writableStore (
    [ config.nix.package.out ] ++ config.vivarium.nixDatabase.extraRoots
  );
  registration = pkgs.closureInfo { rootPaths = roots; };

  # A database over `roots`, built as a NixOS guest's is (default.nix
  # `vivariumNixDatabase` says why each step is there).
  database =
    pkgs.runCommand "vivarium-image-nix-database"
      {
        nativeBuildInputs = [
          pkgs.nix
          pkgs.sqlite
        ];
      }
      ''
        export USER=nobody
        export NIX_REMOTE="local?root=$PWD"
        nix-store --load-db < ${registration}/registration
        sqlite3 nix/var/nix/db/db.sqlite 'UPDATE ValidPaths SET registrationTime = 0'
        sqlite3 nix/var/nix/db/db.sqlite '.dump' > db.dump
        mkdir -p $out
        sqlite3 $out/db.sqlite '.read db.dump'
        cp nix/var/nix/db/schema $out/schema
        sqlite3 $out/db.sqlite 'pragma journal_mode = wal' > /dev/null
        test -s $out/db.sqlite
      '';

  rootList = pkgs.writeText "vivarium-image-roots" (lib.concatMapStrings (root: "${root}\n") roots);

  /*
    A writable /nix: the host's view as the lower layer, a tmpfs as the
    upper. Not the root disk: it has the image's own size, and Leap's had
    no room for Nix's closure ("No space left on device", measured in
    havsorm's fleet). Guest memory is a sparse file, so the host pays
    for what Nix writes, and it is lost at poweroff, as a NixOS guest's
    store writes are.

    The database registers every path the view holds, and each root is a
    GC root. Nix's collector deletes a store entry its database does not
    know (gc.cc, "delete all paths that are invalid"), so without both a
    collection in the guest deletes the agent.
  */
  mountStore =
    if cfg.writableStore then
      ''
        if ! mountpoint -q /nix; then
          mkdir -p /run/vivarium/host-nix /run/vivarium/nix-rw /nix
          mount -t hostfs none /run/vivarium/host-nix -o "hostfs=$(arg VIVARIUM_STORE)"
          mount -t tmpfs -o mode=0755 tmpfs /run/vivarium/nix-rw
          mkdir -p /run/vivarium/nix-rw/upper /run/vivarium/nix-rw/work
          mount -t overlay overlay -o lowerdir=/run/vivarium/host-nix,upperdir=/run/vivarium/nix-rw/upper,workdir=/run/vivarium/nix-rw/work /nix
        fi
        if [ ! -e /nix/var/nix/db/db.sqlite ]; then
          mkdir -p /nix/var/nix/db /nix/var/nix/gcroots/vivarium
          install -m 0644 ${database}/db.sqlite ${database}/schema /nix/var/nix/db/
          n=0
          while read -r root; do
            n=$((n + 1))
            ln -sfn "$root" "/nix/var/nix/gcroots/vivarium/$n"
          done < ${rootList}
        fi
      ''
    else
      ''
        mountpoint -q /nix || mount -t hostfs none /nix -o "hostfs=$(arg VIVARIUM_STORE)"
      '';

  units = import ./foreign-units.nix { inherit lib pkgs agent; };

  # The runner puts the store view and the artifacts directory on the
  # kernel command line, decided at run time; the seed is built before.
  # util-linux needs `hostfs=`: the bare directory fails under fsconfig(2).
  bootcmd = ''
    arg() { tr ' ' '\n' < /proc/cmdline | sed -n "s/^$1=//p"; }
    mkdir -p /nix /artifacts
    ${mountStore}
    artifacts=$(arg VIVARIUM_ARTIFACTS)
    if [ -n "$artifacts" ]; then mountpoint -q /artifacts || mount -t hostfs none /artifacts -o "hostfs=$artifacts"; fi
    cp ${units}/* /run/systemd/system/
    systemctl daemon-reload
    systemctl start --no-block vivarium-journal.service vivarium-agent.service
  '';

  # The disk has the image's own size: there is nothing to grow into,
  # and xfs_growfs fails under UML, which fails cloud-init's network stage.
  userData = {
    resize_rootfs = false;
    growpart.mode = "off";
  }
  // cfg.userData
  // {
    bootcmd = [ bootcmd ] ++ (cfg.userData.bootcmd or [ ]);
  };

  # Each interface by its MAC, renamed as a NixOS guest names it. vec0
  # has no fixed MAC under UML, so it goes by its name.
  networkConfig = {
    version = 2;
    ethernets = {
      vec0 = {
        match.name = "vec0";
        dhcp4 = true;
        dhcp6 = true;
      };
    }
    // lib.listToAttrs (
      map (nic: {
        inherit (nic) name;
        value = {
          match.macaddress = nic.mac;
          set-name = nic.name;
          inherit (nic) addresses;
        };
      }) config.vivarium.nics
    );
  };

  # JSON is YAML, so `builtins.toJSON` writes every file cloud-init reads.
  seed =
    pkgs.runCommand "vivarium-seed-${config.networking.hostName}"
      {
        nativeBuildInputs = [
          pkgs.dosfstools
          pkgs.mtools
        ];
        userData = "#cloud-config\n" + builtins.toJSON userData;
        metaData = builtins.toJSON {
          instance-id = config.networking.hostName;
          local-hostname = config.networking.hostName;
        };
        networkConfig = builtins.toJSON networkConfig;
        passAsFile = [
          "userData"
          "metaData"
          "networkConfig"
        ];
      }
      ''
        cp $userDataPath user-data
        cp $metaDataPath meta-data
        cp $networkConfigPath network-config
        truncate -s 2M $out
        mkfs.vfat -n CIDATA $out >/dev/null
        mcopy -i $out user-data meta-data network-config ::/
      '';
in
{
  options.vivarium.image = mkOption {
    default = null;
    description = ''
      Boot another distribution's cloud image instead of NixOS. UML
      backend only. Take one from `vivarium.images`, and add to its
      cloud-init with `userData`.

      The guest runs the vivarium agent, so `succeed`, the journal
      stream and `/artifacts` work as on NixOS. `switch_to` and
      `add_closure` do not: there is no NixOS to switch.
    '';
    type = types.nullOr (
      types.submodule {
        options = {
          disk = mkOption {
            type = types.path;
            description = "The cloud image, as qcow2.";
          };
          partition = mkOption {
            type = types.ints.positive;
            description = "The partition that holds the root filesystem.";
          };
          init = mkOption {
            type = types.str;
            default = "/usr/lib/systemd/systemd";
            description = "The program in the image that the kernel starts as PID 1.";
          };
          kernelParams = mkOption {
            type = types.listOf types.str;
            default = [ ];
            description = "More kernel parameters, such as a `systemd.mask=` for a unit that fails under UML.";
          };
          writableStore = mkOption {
            type = types.bool;
            default = false;
            description = ''
              Make `/nix` writable, with a Nix database over the paths the
              guest boots with, as a NixOS guest has. For a test that
              installs Nix on the image, or that runs Nix there. Writes go
              to memory, within `vivarium.memory`, and are lost at
              poweroff.

              Without it, `/nix` is the host's store view, read-only, and
              Nix in the guest cannot open a local store.

              The runner registers a path `add_closure` brings in later
              with the guest's own Nix (`config.nix.package`), which the
              view holds for that.
            '';
          };
          userData = mkOption {
            type = types.attrsOf types.anything;
            default = { };
            example = {
              users = [
                {
                  name = "ansible";
                  ssh_authorized_keys = [ "ssh-ed25519 ..." ];
                }
              ];
            };
            description = ''
              cloud-config, written as JSON. A `bootcmd` here runs after
              the one that starts the agent.
            '';
          };
        };
      }
    );
  };

  config = lib.mkIf (cfg != null) {
    assertions = [
      {
        assertion = config.vivarium.backend == "uml";
        message = "vivarium.image boots under UML only; this guest is ${config.vivarium.backend}.";
      }
    ];
    vivarium.kind = "image";
    # Measured: Leap leases `vec0` from the router (checks.suse-router).
    # A guest whose uplink joins a segment of the test's has its own DHCP.
    vivarium.uplink.wantsRouter = lib.mkDefault (config.vivarium.uplink.segment == null);
    vivarium.rootImage = cfg.disk;
    vivarium.nixDatabase.enable = cfg.writableStore;
    vivarium.boot = {
      root = {
        format = "qcow2";
        inherit (cfg) partition;
      };
      # No initrd, so nothing has made /dev/disk/by-uuid when
      # systemd-remount-fs looks root up in fstab, and it fails the boot.
      # The kernel mounted root `rw` already. Measured on Leap 16.0.
      kernel.cmdline = lib.concatStringsSep " " (
        [
          "init=${cfg.init}"
          "systemd.mask=systemd-remount-fs.service"
        ]
        ++ cfg.kernelParams
      );
    };
    vivarium.launch.config = lib.mkIf (config.vivarium.backend == "uml") {
      seed = "${seed}";
      # UML reads raw disks, and a cloud image is qcow2: the runner converts
      # it into the run directory, sparse, rather than the store holding the
      # raw form, which a NAR cannot keep sparse.
      inherit (tools) qemuImg;
    };
    # The agent's closure: what the guest's store view holds.
    vivarium.closure = pkgs.closureInfo {
      rootPaths =
        roots
        ++ lib.optionals cfg.writableStore [
          database
          rootList
        ];
    };
  };
}
