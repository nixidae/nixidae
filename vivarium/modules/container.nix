# The guest, when the backend is a container.
#
# No kernel and no disk: the runner starts this system's init under crun,
# as the user who started the run, with an overlay over the host's
# /nix/store. See vivarium_runner/container.py and Area 8 of
# docs/design/history/running-anywhere.md.
{
  config,
  lib,
  pkgs,
  hostPkgs,
  ...
}:
let
  cfg = config.vivarium;
  tools = import ./tools.nix {
    pkgs = hostPkgs;
    inherit lib;
  };
in
lib.mkMerge [
  { vivarium.backendNames = [ "container" ]; }
  (lib.mkIf (cfg.backend == "container") {
    vivarium.launch = {
      backend = "container";
      config = { inherit (tools) crun setpriv bindfs; };
    };
    # `uid-range`: 65536 ids and a cgroup of its own, which a plain sandbox
    # build does not have. With `nestedVirtualization` the container binds
    # the host's /dev/kvm.
    vivarium.requiredSystemFeatures = [ "uid-range" ] ++ lib.optional cfg.nestedVirtualization "kvm";

    assertions = [
      {
        # crun passes no /dev/fuse, and seccomp refuses the setuid bit that
        # unprivileged mounts need (nixidae/nixidae#1498).
        assertion = !config.programs.fuse.enable;
        message = "vivarium: guest ${config.networking.hostName} enables programs.fuse, and a container guest has no FUSE. Use another backend for it.";
      }
    ];

    boot.isContainer = true;
    # isContainer shares the host's resolv.conf, which guest.nix's resolved
    # refuses. The guest resolves the way the other backends do.
    networking.useHostResolvConf = false;

    # No serial line. The runner binds a directory at /run/host/agent, and
    # the agent listens on a socket in it.
    vivarium.agentDevice = "unix:/run/host/agent/sock";

    # A Nix build's seccomp filter refuses setuid bits, and the runner says
    # so with a file (vivarium_runner.container.NO_SETUID). Skipped rather than
    # failed: without it every sandboxed boot is "degraded". By hand the
    # file is absent and the wrappers are made as usual.
    systemd.services.suid-sgid-wrappers.unitConfig.ConditionPathExists = "!/run/host/agent/no-setuid";

    # nixpkgs' PAM runs `/run/wrappers/bin/unix_chkpwd` in the account step,
    # and sshd refuses root without it (nixidae/nixidae#2330). A copy with no
    # setuid bit serves a caller that is root, which reads /etc/shadow itself.
    systemd.services.unix-chkpwd-without-setuid = lib.mkIf (config.security.wrappers ? unix_chkpwd) {
      description = "Give PAM's password helper to root's services";
      wantedBy = [ "sysinit.target" ];
      before = [
        "sysinit.target"
        "shutdown.target"
      ];
      conflicts = [ "shutdown.target" ];
      unitConfig = {
        ConditionPathExists = "/run/host/agent/no-setuid";
        DefaultDependencies = false;
        RequiresMountsFor = [
          "/nix/store"
          "/run/wrappers"
        ];
      };
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${lib.getExe' pkgs.coreutils "install"} -D --mode=0755 ${config.security.wrappers.unix_chkpwd.source} /run/wrappers/bin/unix_chkpwd";
      };
    };

    # Every container maps root to the same host user, so every guest's
    # keys count against one quota of 200 (kernel.keys.maxkeys). A system
    # service gets a private session keyring by default, so 30 guests
    # used it up during boot (nixidae/nixidae#903). `inherit` shares the
    # manager's keyring and makes no key per service.
    systemd.packages = [
      (pkgs.writeTextDir "etc/systemd/system/service.d/10-vivarium-keyring.conf" ''
        [Service]
        KeyringMode=inherit
      '')
      # The store is one bind per path, and systemd makes a mount unit of
      # each. By default shutdown runs `umount` for all of them at once:
      # 5650 processes on one host, load 534 (measured). Without the
      # default dependencies they do not conflict with umount.target, and
      # the kernel drops them with the mount namespace.
      (pkgs.writeTextDir "etc/systemd/system/nix-store-.mount.d/10-vivarium-shutdown.conf" ''
        [Unit]
        DefaultDependencies=no
      '')
    ];

    # isContainer's login prompt, on the console the runner reads.
    systemd.services.console-getty.enable = false;

    # isContainer sets `daemon`, for a nixos-container that uses its host's
    # daemon. This guest runs its own, as the other backends do, and there
    # a user's `nix daemon` inherited `daemon` and served itself through its
    # own socket, one worker per connection until the test timed out.
    # `auto` is what Nix reads when the variable is absent; NixOS cannot
    # remove a variable, only replace it.
    environment.variables.NIX_REMOTE = lib.mkForce "auto";

    # A container cannot mount these, and systemd reports the failure as a
    # degraded system (measured).
    systemd.suppressedSystemUnits = [
      "sys-kernel-debug.mount"
      "sys-kernel-tracing.mount"
    ];

    /*
      The root filesystem's starting point, which the runner copies per run.

      A directory and not a disk image: a container's root is a directory on
      the host. It holds only what must exist before the init runs; the
      store is the host's, under an overlay whose upper and work
      directories are the two here, so a guest writes to its own store.
    */
    system.build.vivariumRootImage = pkgs.runCommand "container-root" { } ''
      mkdir -p $out/{etc,var,root,home,artifacts,nix/store,nix/var,.nix-upper,.nix-work}
      # Without it nix-daemon.socket is skipped silently -- see image.nix.
      mkdir -p $out/nix-state/nix/daemon-socket
      ${lib.optionalString cfg.nixDatabase.enable ''
        mkdir -p $out/nix-state/nix/db
        install -m 0644 ${config.system.build.vivariumNixDatabase}/db.sqlite $out/nix-state/nix/db/
        install -m 0644 ${config.system.build.vivariumNixDatabase}/schema $out/nix-state/nix/db/
        test -s $out/nix-state/nix/db/db.sqlite''}
    '';

    # No kernel: the launcher execs the system's init. A guest kind with
    # its own init sets `vivarium.boot.init`.
    vivarium.boot.system = lib.mkIf (cfg.kind == "nixos") "${config.system.build.toplevel}";
  })
]
