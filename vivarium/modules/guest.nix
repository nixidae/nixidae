# The guest system: what a NixOS configuration has to look like to come
# up as a UML process and be drivable from the host.
{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  cfg = config.vivarium;

  hex = n: (lib.optionalString (n < 16) "0") + lib.toHexString n;

  # "192.168.99.2/24" -> { address = "192.168.99.2"; prefixLength = 24; }
  parseCidr =
    cidr:
    let
      parts = lib.splitString "/" cidr;
    in
    {
      address = lib.elemAt parts 0;
      prefixLength = lib.toIntBase10 (lib.elemAt parts 1);
    };

  uplink = import ../nix/uplink.nix;

  # A segment interface with no static address leases one where the run's
  # router serves DHCP. Not the router's own interface there.
  leases =
    nic:
    let
      router = cfg.segments.${nic.segment}.router or null;
    in
    nic.addresses == [ ] && router != null && router.dhcp && !cfg.router.enable;
in
{
  boot.kernelPackages = lib.mkDefault pkgs.linuxPackages_latest;

  # Under UML there is no firmware, no bootloader and no initrd: the
  # kernel jumps straight into /init on the root image (see image.nix),
  # nothing is modular, and there is no /lib/modules. A QEMU guest boots
  # the stock NixOS kernel, where every virtio driver is a module, so it
  # keeps the initrd and the modprobe script. See qemu.nix.
  boot.initrd.enable = lib.mkIf (cfg.backend == "uml") false;
  boot.loader.grub.enable = false;
  boot.loader.systemd-boot.enable = cfg.efi;
  # Without `vivarium.efi`, a QEMU or krun guest's bootloader is the
  # runner: after a reboot it boots the bootspec this writes. See
  # `Machine._watch` in vivarium-runner.
  system.build.installBootLoader = lib.mkIf (!cfg.efi) (
    if
      lib.elem cfg.backend [
        "qemu"
        "krun"
      ]
    then
      lib.getExe (
        pkgs.writers.writePython3Bin "vivarium-install-bootloader" {
          flakeIgnore = [ "E501" ];
        } ./scripts/install-bootloader.py
      )
    else
      lib.getExe' pkgs.coreutils "true"
  );
  # A container has no modules either, and NixOS defines no modprobe
  # script under `boot.isContainer`, so the entry must still get a text.
  system.activationScripts.modprobe.text = lib.mkIf (
    !lib.elem cfg.backend [
      "qemu"
      "krun"
    ]
  ) (lib.mkForce "");

  /*
    No bind of /nix/store on top of /nix.

    NixOS binds /nix/store onto itself in stage 2, to give it `ro,nodev,
    nosuid`.  Here /nix is one overlay on purpose -- see image.nix -- and
    that bind puts /nix/store back inside it as a mount of its own, which
    is the shape image.nix exists to avoid.  A pod that binds the node's
    /nix through a kubelet `subPath` then sees an empty store.

    Asking for no options is what stops the bind: stage 2 makes it only
    when an option it wants is missing.

    A guest is a test fixture with one user, and its store is the host's
    over hostfs -- read-only there, whatever this says.  `ro` would be
    wrong in any case, because activation writes to the overlay.
  */
  boot.nixStoreMountOpts = lib.mkForce [ ];

  /*
    The guest's Nix state is its own, never the host's.

    `/nix` is an overlay over the host's `/nix`, so without this the lower
    layer contributes the host's `/nix/var` -- including
    `db/big-lock`, which is `root:root 0600`. The guest is root, but the
    process serving the store to it is not: virtiofsd under QEMU, the UML
    process under UML, both running as whoever started the test. So the
    copy-up fails and Nix reports `opening lock file ...: Permission
    denied`, or the registration load fails one step earlier.

    Inside a Nix build sandbox the question never comes up, because `/nix`
    there holds nothing but `store`. That is exactly why it was worth
    fixing: without this the sandboxed and unsandboxed runs differ, and
    the one that breaks is the one you reach for while iterating.

    A bind from the root disk rather than a tmpfs, because the database
    for a large closure is megabytes and a tmpfs charges them to the RAM
    the guest is running in.

    This does not split the store. `/nix/store` stays inside the `/nix`
    overlay, so a pod binding the node's `/nix` through a kubelet
    `subPath` still sees it -- see modules/image.nix. Only `/nix/var`
    would be missing from such a bind, and nothing asks for it.
  */
  fileSystems."/nix/var" = {
    device = "/nix-state";
    fsType = "none";
    options = [ "bind" ];
    depends = [ "/nix" ];
  };

  /*
    The database boots in WAL mode with no `-wal` and `-shm` beside it,
    which a running host never has: something there always has it open.
    A read-only WAL reader that cannot write the directory needs both
    files to exist, so until a root Nix process opened the database,
    such a reader failed with "unable to open database file". Measured
    with harmonia, whose cache serves as a DynamicUser: HTTP 500 on every
    narinfo.

    `persist_wal` keeps both files when this connection closes; a plain
    open deletes them again on close (measured with sqlite 3).
  */
  systemd.services.vivarium-nix-db = lib.mkIf config.vivarium.nixDatabase.enable {
    description = "Give the Nix database the WAL files a running host has";
    wantedBy = [ "sysinit.target" ];
    before = [
      "sysinit.target"
      "nix-daemon.service"
    ];
    after = [ "local-fs.target" ];
    unitConfig = {
      DefaultDependencies = false;
      RequiresMountsFor = "/nix/var/nix/db";
    };
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      StandardOutput = "null";
      ExecStart = "${lib.getExe pkgs.sqlite} /nix/var/nix/db/db.sqlite '.filectrl persist_wal 1' 'select count(*) from ValidPaths'";
    };
  };

  # vec0 is the uplink (the relay's NAT and the inbound ports); each of
  # `vivarium.interfaces` is an L2 link to the peers on its segment.
  networking = {
    useNetworkd = true;
    useDHCP = false;
    dhcpcd.enable = false;
    # The guest is only reachable through its inbound ports, and a test
    # wants to see what a service does, not what a firewall did to it.
    firewall.enable = lib.mkDefault false;
    /*
      A resolver named here, and not whatever the uplink advertises.

      The host's first nameserver on a systemd-resolved host is the
      127.0.0.53 stub -- an address that inside the guest means the guest.
      A guest told to use it resolves nothing, and says so
      as `lookup registry.k8s.io: no such host` several minutes into a test.
      Every guest CI job failed that way on a GitHub runner while the same
      code passed on a laptop, because a laptop's resolved has public
      fallbacks and a runner's reaches none of them.

      Deriving the right address from the host was two rounds of CI and still
      wrong.  A constant has no host in it to get wrong.  Two of them, so one
      resolver refusing the runner's traffic is not the end of the run.

      `mkDefault`, so a test on a network that resolves neither can say so.
    */
    nameservers = lib.mkDefault [
      "1.1.1.1"
      "8.8.8.8"
    ];
    interfaces = {
      vec0.useDHCP = true;
    }
    // lib.listToAttrs (
      map (
        nic:
        let
          v6 = lib.filter (lib.hasInfix ":") nic.addresses;
          v4 = lib.filter (address: !lib.hasInfix ":" address) nic.addresses;
        in
        lib.nameValuePair nic.name {
          useDHCP = leases nic;
          ipv4.addresses = map parseCidr v4;
          ipv6.addresses = map parseCidr v6;
        }
      ) cfg.nics
    );
  };

  # No duplicate address detection on a segment. The evaluation assigns
  # every address on it, so detection can find no conflict that was not
  # already an evaluation error, and until it finishes an IPv6 address is
  # tentative and cannot be bound: kubeadm's preflight on an IPv6 node
  # failed with "Port 2379 is in use" on its own address, before etcd
  # existed.
  systemd.network.networks = {
    # The resolver the uplink advertises stays off vec0; see below.
    "40-vec0" = {
      dhcpV4Config = {
        UseDNS = false;
        RouteMetric = uplink.metric;
      };
      dhcpV6Config.UseDNS = false;
      ipv6AcceptRAConfig = {
        UseDNS = false;
        RouteMetric = uplink.metric;
      };
    };
  }
  // lib.listToAttrs (
    map (
      nic:
      lib.nameValuePair "40-${nic.name}" (
        lib.mkMerge [
          { networkConfig.IPv6DuplicateAddressDetection = 0; }
          # The data network's default route, ahead of one a test gives at
          # networkd's 1024, and of the uplink's (nix/uplink.nix).
          (lib.mkIf (leases nic) {
            dhcpV4Config.RouteMetric = 512;
            ipv6AcceptRAConfig.RouteMetric = 512;
          })
        ]
      )
    ) cfg.nics
  );

  # Each segment interface by its MAC, which the runner gives NIC n of
  # guest i as 52:54:00:12:n:i. UML names it `vecN` and QEMU after its PCI
  # slot; the guest renames either. A container's tap has its name already.
  systemd.network.links = lib.listToAttrs (
    map (
      nic:
      lib.nameValuePair "10-${nic.name}" {
        # A template's instance gets its index at run time: any of them.
        matchConfig.MACAddress =
          if cfg.template then
            lib.concatMapStringsSep " " (index: "52:54:00:12:${hex nic.nic}:${hex index}") (lib.range 0 255)
          else
            nic.mac;
        linkConfig.Name = nic.name;
      }
    ) cfg.nics
  );
  # Take the address and the route from DHCP, not the resolver.  The
  # router advertises one, resolved adds it to the link, and a link server is
  # queried beside the global ones above -- so whichever answers first
  # decides, which is the non-determinism `nameservers` is here to remove.
  # All three, because a DHCP server can advertise a resolver over DHCPv4,
  # over DHCPv6 and in a router advertisement, and one of them left open
  # puts the address back on the link. Set in `systemd.network.networks` above.

  # vec0 gets its address within a second; blocking boot on a
  # 90s timeout only ever makes tests slower.
  systemd.network.wait-online.enable = false;

  # ttyS0 belongs to the agent below -- a getty on it would eat the RPC
  # frames.  Nothing is attached to tty1 either, so that getty only ever
  # fails.  The rest is weight a throwaway guest has no use for.
  systemd.services."serial-getty@".enable = false;
  systemd.services."serial-getty@ttyS0".enable = false;
  # Disabling the template also disables the autovt@ alias logind spawns.
  systemd.services."getty@".enable = false;
  systemd.services.resolvconf.enable = false;
  systemd.services.systemd-random-seed.enable = false;
  systemd.services.nsncd.enable = false;
  services.logrotate.enable = false;
  documentation.enable = false;
  documentation.nixos.enable = false;
  # No security.enableWrappers = false here.  It was weight worth dropping
  # until it turned out what it drops.  NixOS runs pam_unix's shadow lookup
  # through a setuid unix_chkpwd -- see security.wrappers in
  # nixos/modules/security/pam.nix -- so without the wrapper directory
  # pam_unix cannot read /etc/shadow and account management returns
  # PAM_AUTHINFO_UNAVAIL for every user.  su and runuser shrug that off as
  # root; sudo treats it as fatal and says "authentication service cannot
  # retrieve authentication info", which names neither PAM nor the wrapper
  # and sends you looking at the user database instead.
  #
  # Measured rather than assumed, because a setuid bit on a guest whose
  # store is hostfs under an overlay is a fair thing to doubt:
  # /run/wrappers is a tmpfs of its own, mounted rw,nodev,relatime and not
  # nosuid, so the bit is set and honoured.  It costs that tmpfs and about
  # 720 KB of wrappers.

  /*
    No io_uring in a UML guest.  UML's memory manager cannot host the
    rings `io_uring_mmap` installs: a process that uses one prints
    `BUG: Bad page map ... file:[io_uring]` once per ring page and then
    takes the guest down, which the host sees as a command that never
    returns.  Measured on pynixd's suite, which forces uvloop.

    The sysctl, and not `UV_USE_IO_URING=0`, which was measured to do
    nothing.  libuv reads that variable only on the SQPOLL path, and there
    as an opt-in.  The ring that panics is the one `uv__platform_loop_init`
    maps with flags 0 on every event loop, and libuv maps that one
    unconditionally since 1.50.0 -- "always use io_uring for epoll
    batching".  Nothing checks that an environment variable changed
    anything, so a variable that does nothing fails with no error.

    2 is "off for everyone": `io_uring_setup` returns -EPERM, and libuv
    gives up before it maps anything.  2 and not 1, because 1 still
    allows `CAP_SYS_ADMIN`.  Guest-wide rather than libuv-only, which is
    what pkgs/uml-kernel wanted and could not get -- `config IO_URING` is
    `bool if EXPERT`, and an EXPERT allnoconfig kernel never reaches
    init.

    The knob is 0644 and takes 0 to 2, so root in a guest can set it back
    to 0 and panic the guest again.  `CONFIG_IO_URING=n` would be the
    absolute version, if the config could say it.
  */
  boot.kernel.sysctl."kernel.io_uring_disabled" = lib.mkIf (cfg.backend == "uml") 2;

  users.mutableUsers = false;
  users.users.root.initialPassword = cfg.rootPassword;

  services.openssh = {
    enable = lib.mkDefault true;
    ports = [ cfg.sshPort ];
    startWhenNeeded = false;
    settings = {
      PermitRootLogin = if cfg.sshPasswordLogin then "yes" else "prohibit-password";
      PasswordAuthentication = cfg.sshPasswordLogin;
      # PAM asks for the same password through it.
      KbdInteractiveAuthentication = cfg.sshPasswordLogin;
    };
    authorizedKeysFiles = [ "/run/vivarium/ssh/%u" ];
  };

  # A copy: sshd refuses a key file that root of the guest does not own, and
  # /artifacts shows the host's owner.
  systemd.services.vivarium-ssh-key = lib.mkIf config.services.openssh.enable {
    description = "Let the run's ssh key in";
    wantedBy = [ "sshd.service" ];
    before = [ "sshd.service" ];
    unitConfig = {
      RequiresMountsFor = "/artifacts";
      ConditionPathExists = "/artifacts/ssh_key.pub";
    };
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${lib.getExe' pkgs.coreutils "install"} -D --mode=0644 /artifacts/ssh_key.pub /run/vivarium/ssh/root";
    };
  };

  # The store reads as uid 65534 on a rootless run, on every backend but krun, and
  # ssh refuses an included config file owned by neither root nor the user
  # running it. NixOS includes this one from systemd's store path, so every
  # user's ssh failed. It only adds `unix/*`, `vsock/*`, `machine/*` and
  # `.host`, which a guest does not reach through ssh.
  programs.ssh.systemd-ssh-proxy.enable = false;

  # The host's end of this is a socketpair, not a terminal, so the agent
  # is reachable before networking exists and inside a build sandbox.
  # Its "ready" line on the console is what the runner waits for.
  #
  # The device differs by backend -- ttyS0 under UML, a virtio-serial port
  # under QEMU, where ttyS0 carries the console -- so the unit is ordered
  # against whichever one this guest got.
  #
  # A container's agent listens on a socket and has no device unit to wait
  # for; one named anyway never appears, and the agent never starts.
  systemd.services.vivarium-agent =
    let
      units = lib.optional (lib.hasPrefix "/dev/" cfg.agentDevice) "${utils.escapeSystemdPath cfg.agentDevice}.device";
    in
    {
      description = "Host control channel on ${cfg.agentDevice}";
      wantedBy = [ "multi-user.target" ];
      # A switch (`vm.switch_to`) must not cut the channel that runs it.
      restartIfChanged = false;
      after = units;
      bindsTo = units;
      environment = {
        VIVARIUM_AGENT_DEVICE = cfg.agentDevice;
      }
      // lib.optionalAttrs cfg.cloud { VIVARIUM_CLOUD = "1"; };
      serviceConfig = {
        ExecStart = lib.getExe config.system.build.vivariumAgentPackage;
        # The commands the agent runs are in its unit. systemd's default,
        # `stop`, stops the whole unit when the kernel kills one of them
        # for memory: the command's own failure became "the guest stopped
        # answering".
        OOMPolicy = "continue";
        StandardOutput = "journal+console";
        StandardError = "journal+console";
      };
    };

  /*
    A template's instance learns who it is from the file the runner wrote
    before it booted: its name, each interface's addresses, and the user
    data the launch carried. Drop-ins under /run, not `ip addr add`:
    networkd removes an address it did not configure.
  */
  systemd.services.vivarium-instance = lib.mkIf cfg.template {
    description = "Take this instance's name and addresses";
    wantedBy = [ "systemd-networkd.service" ];
    before = [ "systemd-networkd.service" ];
    unitConfig = {
      DefaultDependencies = false;
      RequiresMountsFor = "/artifacts";
    };
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${
        pkgs.writers.writePython3 "vivarium-instance" { flakeIgnore = [ "E501" ]; } ./instance.py
      } /artifacts/instance.json";
    };
  };

  /*
    Before the agent, so the stream is running by the time the host sees
    "ready" and sends its first command. `--follow` alone starts at the
    last 10 entries; `--no-tail` with `--boot` carries everything this
    boot logged before the unit started.

    `--output-fields` keeps an entry to what a reader filters on; the
    cursor and timestamps journalctl always adds come along anyway.

    journald tells a follower of new entries some 0.4 s late, so at its stop
    the stream asks for the rest (`--synchronize-on-exit`). It is up from
    before sysinit.target, so that systemd stops it after every ordinary
    service, whose last lines it then still has (nixidae/nixidae#2380).
  */
  systemd.services.vivarium-journal = lib.mkIf cfg.journal {
    description = "Stream the journal to the host";
    wantedBy = [ "sysinit.target" ];
    # A restart truncates journal.jsonl.
    restartIfChanged = false;
    before = [
      "sysinit.target"
      "shutdown.target"
    ];
    # A follower that starts before the journal moves to /var sees nothing after the move.
    after = [
      "systemd-journald.service"
      "systemd-journal-flush.service"
    ];
    conflicts = [ "shutdown.target" ];
    unitConfig = {
      DefaultDependencies = false;
      RequiresMountsFor = "/artifacts";
    };
    serviceConfig = {
      ExecStart = lib.escapeShellArgs [
        "${config.systemd.package}/bin/journalctl"
        "--follow"
        "--synchronize-on-exit=yes"
        "--no-tail"
        "--boot"
        "--output=json"
        "--output-fields=MESSAGE,PRIORITY,_SYSTEMD_UNIT,SYSLOG_IDENTIFIER,_PID,_TRANSPORT"
      ];
      StandardOutput = "truncate:/artifacts/journal.jsonl";
      # Else a warning of journalctl goes into the stream.
      StandardError = "journal";
      # Four steps at the worst, and the host kills a guest 20 s after it asked for the poweroff.
      TimeoutStopSec = 3;
    };
  };

  /*
    No unit for the Nix database.

    There was one, and it loaded a registration at every boot.  The
    database is built with the image now -- see `system.build.
    vivariumNixDatabase` -- and sits on it under `/nix-state`, which the bind
    above puts at `/nix/var`.  So it is there before pid 1, and the check
    that it is there belongs to the image derivation, where a missing file
    stops a build rather than a boot.

    Nothing orders against "the store is usable".  It is usable as soon
    as `/nix/var` is mounted, which is `local-fs.target`,
    which every ordinary service is already after.
  */

  system.stateVersion = lib.mkDefault "25.05";
}
