# Makes a NixOS configuration bootable under User-Mode Linux.
#
# UML compiles the kernel as an ordinary Linux program, so a "VM" here is
# just a process: no KVM, no root, no tap devices.  The pieces are split
# across three files:
#
#   default.nix  the vivarium options and the packages a guest needs
#   guest.nix    what the guest system itself looks like
#   image.nix    the root image and /init
#
# lib.nix applies it to the sources, for the packages a guest takes from
# another source (dinix's dinit-client).
{ sources }:
{
  config,
  lib,
  pkgs,
  hostPkgs,
  extendModules,
  ...
}:
let
  inboundEntry = lib.types.submodule {
    options = {
      guest = lib.mkOption {
        type = lib.types.port;
        description = "The port it reaches inside the guest.";
      };

      host = lib.mkOption {
        type = lib.types.nullOr lib.types.port;
        default = null;
        description = ''
          The port to listen on, on the host. `null` takes any free port
          when the guest boots; `<out>/access.json` and
          `Machine.reachable` name it. A fixed port that is taken, or
          below `net.ipv4.ip_unprivileged_port_start`, fails the boot.
          A run in a Nix build, or with `--random-ports`, takes any free
          port for every entry.
        '';
      };

      protocols = lib.mkOption {
        type = lib.types.listOf (
          lib.types.enum [
            "tcp"
            "udp"
          ]
        );
        default = [ "tcp" ];
        description = ''
          The protocols to forward. With more than one, every protocol
          gets the same host port.
        '';
      };

      address = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "0.0.0.0";
        description = ''
          The host address to listen on. `null`: 127.0.0.1, which every
          guest of every run shares. Anything else is taken literally,
          so `0.0.0.0` reaches the guest from off the machine.
        '';
      };
    };
  };

  interfaceType = lib.types.submodule {
    options = {
      segment = lib.mkOption {
        type = lib.types.str;
        example = "fabric-a";
        description = ''
          The Ethernet segment this interface is plugged into.  Every
          interface in a run naming the same segment is on one link.
        '';
      };
      addresses = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
        example = [
          "10.0.0.1/31"
          "fd00:a::1/64"
        ];
        description = ''
          Static addresses with their prefix length, IPv4 or IPv6.  Empty
          leaves the interface with its IPv6 link-local address alone.
        '';
      };
      link = lib.mkOption {
        type = import ./link-type.nix lib;
        default = { };
        example = {
          delay = "20ms";
          loss = "1%";
        };
        description = ''
          This interface's cable: delay, loss and a rate in each
          direction. The guest shapes its own device, and holds the
          delayed frames in its memory.
        '';
      };
    };
  };

  tools = import ./tools.nix {
    pkgs = hostPkgs;
    inherit lib;
  };

  hex = n: (lib.optionalString (n < 16) "0") + lib.toHexString n;

  # `vec1` first, so the `lan` shorthand keeps the NIC and MAC it always
  # had; the rest by name. UML names NIC n `vecN` before the guest renames
  # it, which is why no other `vecN` may be a name.
  nicsOf =
    interfaces: index: mtu: segments:
    let
      names = lib.attrNames interfaces;
      ordered = lib.optional (interfaces ? vec1) "vec1" ++ lib.filter (name: name != "vec1") names;
    in
    lib.imap1 (
      nic: name:
      let
        inherit (interfaces.${name}) segment addresses;
        own = segments.${segment}.mtu or null;
      in
      {
        inherit
          name
          nic
          segment
          addresses
          ;
        mtu = if own != null then own else mtu;
        mac = "52:54:00:12:${hex nic}:${hex index}";
      }
    ) ordered;
in
{
  # The guest kinds (appliance, image, routeros, sonic, vyos) are not here:
  # a guest imports the one it is, from `nixosModules`.
  imports = [
    ./container.nix
    ./guest.nix
    ./image.nix
    ./kept.nix
    ./lab.nix
    ./link.nix
    ./netdevs.nix
    ./needs.nix
    ./nftables.nix
    ./qemu.nix
    ./router.nix
    ./sensors.nix
    ./store.nix
    (lib.mkRemovedOptionModule [ "vivarium" "forward" ] ''
      Use `vivarium.inbound`, one entry per guest port: `{ guest = 80; }` takes
      any free host port, `{ host = 8080; guest = 80; }` a fixed one.
    '')
  ]
  ++
    map
      (
        option:
        lib.mkRemovedOptionModule [ "vivarium" "typeCheck" option ] (
          if option == "extraPackages" then
            "Set the run's `python.packages` in mkTest."
          else
            "Set the run's `typeCheck.${option}` in mkTest."
        )
      )
      [
        "enable"
        "extraPackages"
        "strict"
        "ignore"
      ];

  options.vivarium = {
    backendNames = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      description = ''
        The backends this guest can take: the values `backend` accepts.
        Each backend's module adds its own name, outside its `mkIf` on
        `backend`. A backend another package adds is a NixOS module that
        adds its name here, and a `vivarium.backends` entry point that the
        runner loads.
      '';
    };

    backend = lib.mkOption {
      type = lib.types.enum config.vivarium.backendNames;
      default = "uml";
      description = ''
        Which machine a guest becomes.

        `uml` is a process: no KVM, no root, no tap device, nothing asked
        of the host. `qemu` needs `/dev/kvm` to be worth running, and is
        then multiprocessor and much faster. `krun` is a libkrun microVM
        with the same kernel, initrd and disk as `qemu`. It serves the store
        through a DAX window, so a guest keeps no copy of the store pages it
        reads, but it has no monitor: no screen, and no `shrink` or `grow`.
        `container` runs the system
        under rootless crun on the host's own kernel: no kernel boot, but
        no kernel of its own either, and the host needs user namespaces,
        subordinate ids and a writable cgroup. Its relay reaches the
        egress over unix sockets. One segment can hold guests of every
        backend.

        The guest is the same NixOS configuration either way, and so is
        the test script. What changes is the kernel and how `/nix`
        arrives: UML has a kernel of its own and mounts the store over
        hostfs. QEMU and krun boot the guest's NixOS kernel with an initrd
        and mount the store over virtiofs. A container runs on the host's
        kernel and gets the store as a bind mount.
      '';
    };

    template = lib.mkOption {
      type = lib.types.bool;
      default = false;
      internal = true;
      description = ''
        Set by `mkTest` for a guest of `templates`: the runner boots it
        as many times as a phase asks, each with its own index. The guest
        then matches its interfaces on any index, and takes its name and
        addresses from `/artifacts/instance.json` at boot.
        nixidae/nixidae#1408.
      '';
    };

    cloud = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Serve vivarium's cloud API at `/run/vivarium/cloud.sock`: this
        guest launches, lists and terminates guests of the run's
        `templates`, over the host's control channel. No guest network
        is needed. `vivarium_agent/cloud.py` holds the API.
        nixidae/nixidae#1408.
      '';
    };

    index = lib.mkOption {
      type = lib.types.ints.unsigned;
      default = 0;
      description = ''
        This guest's position in its test, set by `mkTest`.

        It is what keeps two guests on one segment apart: their MAC
        addresses carry it, and under QEMU the interface names are
        matched on those MACs.
      '';
    };

    agentDevice = lib.mkOption {
      type = lib.types.str;
      default = "/dev/ttyS0";
      internal = true;
      description = ''
        The device the in-guest agent serves on. The backend decides it,
        because the console has to go somewhere else.
      '';
    };

    memory = lib.mkOption {
      type = lib.types.either lib.types.str (
        lib.types.submodule {
          options.scale = lib.mkOption {
            type = lib.types.addCheck lib.types.number (x: x > 0) // {
              description = "positive number";
            };
            description = "The host's available memory times this, at least 512M.";
          };
        }
      );
      default =
        if config.vivarium.backend == "krun" then
          { scale = 1; }
        else if config.vivarium.backend == "qemu" then
          "512M"
        else
          "256M";
      defaultText = lib.literalExpression ''if backend is "krun" then { scale = 1; } else if backend is "qemu" then "512M" else "256M"'';
      example = "1024M";
      description = ''
        Guest RAM, as UML's `mem=` and QEMU's `-m` both take it, or
        `{ scale = s; }` for the host's `MemAvailable` times `s`, which the
        runner reads when the guest starts. A krun guest gets the scale by
        default: it backs only the pages it touches, and free page
        reporting gives freed pages back, so a high ceiling costs the host
        nothing until the guest uses it. Each guest reads the host on its
        own, so guests that start together can each get the whole host.

        A ceiling rather than a cost, under UML. The guest's memory is
        a sparse file and the guest punches holes in it as it frees
        pages, so the host pays for what a guest is using rather than
        for what it has ever used. `vm.memory.host_kib()` is that number.

        Under UML, below about 192M the guest runs out of memory while
        systemd and Python are both resident.

        A QEMU guest needs more for the same work, which is why the
        default is not one number. It boots a stock NixOS kernel with its
        modules and a systemd initrd, where UML boots one kernel with
        everything built in. Measured: at 256M the agent reaches
        its ready line and the guest runs out of memory seconds later,
        inside the build sandbox, on a guest that passes the same test
        outside it.
      '';
    };

    reclaim = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = config.vivarium.backend == "krun";
        defaultText = lib.literalExpression ''backend == "krun"'';
        description = ''
          Reclaim memory the guest has not touched for `minAge`, with the
          kernel's DAMON_RECLAIM. QEMU and krun guests only.

          A guest keeps its page cache while it has free memory, and the
          host pays for every cached page. A free page costs the host
          nothing: the balloon reports it and the host takes it back. So
          a guest that drops cold cache gives its memory to the host by
          itself, with no balloon request.

          On by default under krun, which is for dense guests: its store
          reads cost the guest no cache, so what is left to reclaim is the
          guest's own disk and its processes' files.
        '';
      };
      minAge = lib.mkOption {
        type = lib.types.ints.positive;
        default = 120;
        example = 30;
        description = ''
          Seconds a region of memory goes unaccessed before it is
          reclaimed. DAMON_RECLAIM's own default.
        '';
      };
    };

    seccomp = lib.mkOption {
      type = lib.types.enum [
        "auto"
        "on"
        "off"
      ];
      default = "auto";
      example = "off";
      description = ''
        How UML catches a guest process's syscalls. Ignored by QEMU.

        `on` installs a seccomp filter and lets the guest's own signal
        handler do the memory management, which costs fewer context
        switches per minor fault -- a few percent of throughput and about
        five seconds of boot. `auto` uses it where the host allows the
        filter and falls back to ptrace where it does not. `off` is the
        ptrace userspace, which is a decade older and much better tested.

        UML's own `--help` says the filter "is not (yet) restrictive
        enough to prevent userspace from reading and writing all physical
        memory", so a guest process can corrupt the guest kernel's own
        structures.

        This is not the lever for a panic in the memory manager:
        nixidae/nixidae#428 panics on both userspaces, and the cause was
        io_uring. See modules/guest.nix.
      '';
    };

    uml = {
      smp = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Build this guest's UML kernel with SMP, so that `cpus` gives it
          that many processors (UML's `ncpus=`). Without it a UML guest
          has one processor, whatever `cpus` says. Ignored by the other
          backends.

          Measured on Linux 7.2.9: an SMP kernel at one processor is
          about 2x slower than the uniprocessor kernel on fork+exec, page
          faults and stat, and 4 processors run 4 parallel jobs about 3x
          faster. It pays only for a guest that runs much in parallel.
          SMP needs the seccomp userspace: see `seccomp`.
        '';
      };

      speed = {
        enable = lib.mkEnableOption ''
          the out-of-tree UML speed patch (pkgs/uml-kernel/0004): the
          stub and the kernel spin briefly before they sleep on a
          handoff, and a fault on fresh anonymous memory maps the
          following pages too. Measured: systemd's userspace boot
          6.56 s -> 4.98 s, 256 MiB of faults 1073 -> 236 ms
          (nixidae/nixidae#1412). The kernel is a separate build'';

        spin = lib.mkOption {
          type = lib.types.nullOr lib.types.ints.unsigned;
          default = null;
          example = 50;
          description = ''
            Microseconds a handoff spins before it sleeps
            (`seccomp_spin=`); 0 turns the spin off, null keeps the
            kernel's 10. More spin costs host CPU while the guest works:
            at 50, 500 fork+exec took 31% less time and 52% more host
            CPU than with no spin.
          '';
        };

        prefault = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "0";
          description = ''
            The most a fault on fresh anonymous memory maps ahead
            (`prefault=`, bytes with an optional K or M); "0" turns it
            off, null keeps the kernel's 128K.
          '';
        };
      };
    };

    cpus = lib.mkOption {
      type = lib.types.either lib.types.ints.positive (
        lib.types.submodule {
          options.scale = lib.mkOption {
            type = lib.types.addCheck lib.types.number (x: x > 0) // {
              description = "positive number";
            };
            description = "The host's cores times this, rounded, at least one.";
          };
        }
      );
      default =
        if
          lib.elem config.vivarium.backend [
            "qemu"
            "krun"
          ]
        then
          { scale = 1; }
        else
          1;
      defaultText = lib.literalExpression ''if backend is "qemu" or "krun" then { scale = 1; } else 1'';
      example = lib.literalExpression "{ scale = 0.5; }";
      description = ''
        Processors the guest gets: a number, or `{ scale = s; }` for the
        host's cores times `s`. The runner counts the cores when the
        guest starts, so the derivation does not depend on the machine
        that evaluated it: `NIX_BUILD_CORES` inside a build, else the
        cores this process may run on. Each guest sets its own here.
        `vivarium run --cpus [GUEST=]N` or `--cpu-scale [GUEST=]S`
        replaces it for one run: one guest, or every guest not named. QEMU and krun honour
        it; a UML guest only with `uml.smp`, and a container guest not
        at all.

        Worth about 11% on the iperf test at two processors, measured.
        Under UML two vCPUs measured *slower* than one on that same test,
        as the cross-CPU work costs more than the parallelism buys; see
        `uml.smp` for where UML SMP does pay. The backends disagree here,
        so do not carry a number between them.
      '';
    };

    nestedVirtualization = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Give the guest `/dev/kvm`, so it can run virtual machines of its
        own. QEMU, krun and container backends.

        A container guest shares the host's kernel, so it gets the host's
        own `/dev/kvm` as a bind mount, and needs no nesting.

        On QEMU, off, the runner hides `vmx` and `svm` from the guest's CPU. On, it
        passes the host's through, which needs nesting on the host
        (`/sys/module/kvm_{intel,amd}/parameters/nested`), and the guest
        loads KVM for that vendor. Without nesting on the host, the
        guest's `vivarium-kvm` unit fails with the reason.
      '';
    };

    efi = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Boot the guest through UEFI firmware and systemd-boot, as an
        installed machine boots. QEMU backend only.

        The guest gets OVMF, a variable store that lives as long as the
        run, and a second disk with an EFI system partition on `/boot`.
        The first boot loads the kernel directly, and a unit installs
        systemd-boot for the booted system before the agent comes up.
        Each later boot is the firmware's: systemd-boot picks the entry,
        so `boot.loader.systemd-boot` options such as `bootCounting` take
        effect.

        Off, the runner is the bootloader: after a reboot it boots the
        bootspec that the guest's last `switch-to-configuration` wrote.
      '';
    };

    secureBoot = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Give a `vivarium.efi` guest firmware with Secure Boot: OVMFFull,
        with System Management Mode on. The variable store starts empty,
        so the firmware is in Setup Mode and enforces nothing until the
        guest enrolls its own keys. The keys last as long as the run.
      '';
    };

    tpm.enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Give the guest a TPM 2.0: swtpm, as a `tpm-tis` device. QEMU
        backend only.

        The TPM's state lasts as long as the run: a reboot resets its
        PCRs and keeps what the guest stored in it. With `vivarium.efi`,
        the guest gets OVMFFull, which measures the boot into the TPM.
      '';
    };

    disks = lib.mkOption {
      type = lib.types.listOf (
        lib.types.submodule {
          options = {
            name = lib.mkOption {
              # virtio-blk keeps 20 bytes of a serial.
              type = lib.types.strMatching "[A-Za-z0-9_-]{1,20}";
              description = "The disk's serial: the guest finds it as `/dev/disk/by-id/virtio-<name>`.";
            };
            size = lib.mkOption {
              type = lib.types.ints.positive;
              description = "The disk's size in MiB.";
            };
          };
        }
      );
      default = [ ];
      example = [
        {
          name = "data";
          size = 1024;
        }
      ];
      description = ''
        Empty raw disks for the guest, after its own. QEMU backend only.

        Each disk lasts as long as the run: a reboot keeps what the guest
        wrote. The host pays only for the blocks the guest writes. The
        initrd sees each disk, so a guest can unlock LUKS on one in stage 1.
      '';
    };

    display = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Give the guest a screen, a keyboard and a pointer, or a touchscreen
          in the pointer's place (`touch`). QEMU backend only.

          The host reads the screen with QMP's `screendump` and types and
          points with QMP's input commands, so the functions of
          `vm.screen` (`screenshot`, `wait`, `send_chars`, `click`) work whatever
          runs in the guest (`capture` changes who takes the pictures). A getty runs on tty1, so a guest with no compositor
          shows a login prompt.
        '';
      };
      width = lib.mkOption {
        type = lib.types.ints.positive;
        default = 1024;
        description = "Width of the screen in pixels.";
      };
      height = lib.mkOption {
        type = lib.types.ints.positive;
        default = 768;
        description = "Height of the screen in pixels.";
      };
      ppi = lib.mkOption {
        type = lib.types.nullOr (lib.types.numbers.between 1 5000);
        default = null;
        example = 410;
        description = ''
          Pixels per inch: the screen tells the guest its size from this, and a
          compositor may choose its scale by it. The picture has the same
          pixels. The kernel gives the size in whole centimetres (1080x2340 at
          410 is 70x140 mm in `wl_output`); the EDID in
          `/sys/class/drm/*/edid` has the millimetres.

          `null` leaves QEMU's own answer, 100. Fixed for one boot.
        '';
      };
      gpu = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Draw on the host's GPU: OpenGL in the guest goes through virtio-gpu
          to the host's `/dev/dri/renderD128`. Off, the guest draws in
          software. A host without that device refuses to start the guest,
          and so does a Nix build whose sandbox does not have it.

          The guest's driver is Mesa's virgl, whatever GPU the host has. QEMU
          cannot read a frame it drew there, so this needs `capture`.

          The guest's drawing commands run in the host's QEMU process and on
          its GPU driver. That opens far more of the host than a screen drawn in
          software, and a guest can load or hang the GPU that your desktop
          uses. Set it only for a guest you trust with that.
        '';
      };
      capture = lib.mkOption {
        type = lib.types.nullOr (lib.types.nonEmptyListOf lib.types.str);
        default = null;
        example = lib.literalExpression "[ (lib.getExe captureScript) ]";
        description = ''
          A command in the guest that takes the pictures of the screen, in
          place of QEMU. It runs as root with a path added as its last
          argument, and writes the whole screen there: a binary PPM (`P6`, 8
          bits, no comments) of `width` by `height`, within 30 s. A compositor's own screenshot command
          and ImageMagick make one.

          Of a device that `vm.motion.turn` put on its side, a picture of
          `height` by `width` is one the desktop turned already. One that is
          `bottom-up` is taken as turned too, because its size does not say.

          `vm.screen` then has no picture until what the command asks runs;
          `vm.screen.wait` waits for that too.
        '';
      };
      touch = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Give the guest a touchscreen for ten fingers, which the functions of
          `vm.touch` (`tap`, `swipe`, `pinch`) use. Its keyboard is then a virtio
          one, and it has no PS/2 mouse. The initrd has no driver for that
          keyboard, so nothing can be typed there.
        '';
      };
      mouse = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Give the guest a relative mouse, as a desk has, which the functions of
          `vm.mouse` (`move`, `click`, `scroll`) use. It gives distances, so
          the guest's acceleration decides where its pointer goes. The
          absolute `pointer` stays, and is the easier one to aim.

          A guest has this or `touch`, not both. Its keyboard is then a virtio
          one, with no driver in the initrd, so nothing can be typed there.
        '';
      };
      pointer = lib.mkOption {
        type = lib.types.bool;
        default = !config.vivarium.display.touch;
        defaultText = lib.literalExpression "!config.vivarium.display.touch";
        description = ''
          Give the guest an absolute pointer. A phone has none, and a desktop
          can have both.
        '';
      };
    };

    diskSize = lib.mkOption {
      type = lib.types.ints.positive;
      default = 512;
      description = ''
        Size of the guest's root disk in MiB. The Nix store comes from the
        host, so this only has to cover what the guest writes. A container
        guest's root is a directory with no size of its own.
      '';
    };

    startupTimeout = lib.mkOption {
      type = lib.types.ints.positive;
      default = 180;
      example = 600;
      description = ''
        How many seconds the guest's services may take to start, counted
        from when the `boot` phase asks. The phase fails after it, and
        names what still starts. A guest whose services have much to do
        before the boot ends, such as the import of container images, sets
        it higher. `services.vivarium-k8s` does so for its images.

        It is not the limit for the guest to answer at all: a guest that
        never comes up fails sooner.
      '';
    };

    diskFlush = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Carry the guest's disk flushes out on the host's disk. Off, `fsync`
        in the guest returns at once: the guest's disk dies with the run, so
        nothing reads what a flush would save from a power cut. On a busy
        host one flush takes tens of milliseconds, and a test that commits
        to SQLite waits for each.

        On is for a test that measures the disk, or that needs a database
        to be as slow as on a real machine: etcd commits faster here than
        on any node, so a timeout that a slow disk causes does not show.
        A guest with `vivarium.persist` keeps the flushes of what it
        keeps, on or off; a UML, krun or container guest with it keeps
        every flush. A krun guest on macOS always flushes.

        A test that needs this and lacks it shows sync times far under
        what the host's disk can do: microseconds in a container guest.

        A guest that is killed loses nothing: what it wrote is in the
        host's memory, `/artifacts` included. Only a crash of the host
        takes it.

        A container guest answers `fsync`, `fdatasync`, `sync` and `syncfs`
        without a call to the kernel, so there a flush reports no error
        either, and containers inside the guest get the same answer. A
        UML, QEMU or krun guest's kernel flushes, and the host's disk is
        not asked.

        A file opened with `O_SYNC` or `O_DSYNC` still waits in a
        container guest, and under `/artifacts` in a QEMU or krun guest.
      '';
    };

    mtu = lib.mkOption {
      type = lib.types.ints.between 576 65534;
      default = 65000;
      example = 1500;
      description = ''
        MTU of `vec0`, and of each interface whose segment sets no `mtu`.

        A segment is a socketpair, and AF_UNIX only lets about ten
        frames sit in one before the sender blocks, so frame size is
        what decides how much a guest can have in flight: jumbo frames
        are worth roughly twice the throughput of 1500-byte ones.

        The default stops short of 64 KiB on purpose.  The driver keeps
        a receive buffer of `mtu` + 66 bytes per queue slot, and once
        that plus the skb's own footer passes 64 KiB each one costs a
        128 KiB allocation instead.  65520 measures the same as 65000
        and uses twice the memory to do it.

        Set this to 1500 for a test that cares about behaving like real
        Ethernet. A UML guest cannot raise it from inside: the driver
        leaves `max_mtu` at 1500.
      '';
    };

    journal = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Stream this guest's journal to `/artifacts/journal.jsonl` while
        it runs, one JSON object per entry.

        The host follows the file and turns each entry into an event
        that carries the machine and the unit. hostfs and virtiofs are
        both write-through, so an entry is on the host's disk as soon as
        the stream has it. A guest that is killed keeps everything it
        logged up to about half a second before. One that shuts down also
        keeps the last lines of its services.
      '';
    };

    sshPort = lib.mkOption {
      type = lib.types.port;
      default = 4325;
      description = ''
        The port sshd listens on in the guest. The host reaches it only
        with an entry `{ guest = config.vivarium.sshPort; }` in
        `vivarium.inbound`; `<out>/ssh_config` then names the host port.
        Tests drive the guest over the agent instead.
      '';
    };

    rootPassword = lib.mkOption {
      type = lib.types.str;
      default = "uml";
      description = ''
        Root's password on the console. ssh takes the run's own key instead,
        unless `vivarium.sshPasswordLogin` is on. A convenience, not a secret.
      '';
    };

    sshPasswordLogin = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Let ssh take `vivarium.rootPassword`, for a client that cannot use
        `<out>/ssh_config`. Every user of the host reaches a forwarded ssh
        port, so each of them can then log in as root of the guest.
      '';
    };

    inbound = lib.mkOption {
      type = lib.types.listOf inboundEntry;
      default = [ ];
      example = lib.literalExpression ''
        [
          { guest = 80; }                                       # any free host port
          { host = 8080; guest = 80; }                          # host port 8080
          { guest = 53; protocols = [ "tcp" "udp" ]; }
          { address = "0.0.0.0"; host = 9090; guest = 9090; }   # off the machine too
        ]
      '';
      description = ''
        How the host reaches services in this guest: one entry per guest
        port. Nothing reaches the guest from the host but these.

        Two guests of one run cannot ask for the same fixed host port on
        one address; evaluation fails.
      '';
    };

    /*
      Tell Nix, inside the guest, about the store it can already see.

      `/nix/store` in a guest is the host's, over hostfs, with a writable
      overlay on top -- see image.nix.  Every path is there and readable,
      and Nix knows about none of them: there is no `/nix/var/nix/db` at
      all, so `nix-store --query --references <a path that is right there>`
      answers `path '...' is not valid`.

      That is fine for a guest that only runs programs.  It is not fine for
      one that runs Nix: a build or a `nix copy` into a second store finds
      its inputs invalid, tries to substitute them, and a build sandbox has
      no network.  So this builds a database for the closure below, which
      turns a directory the guest can see into a store it can use.

      On by default.  It is built with the image, and measured at 612ms
      and 256K for a minimal guest and 561ms and 268K for a kubeadm control
      plane, cached after the first build.  Against that, a guest without
      one looks identical to a guest with one until something runs Nix,
      and fails then as a network timeout that names nothing.
    */
    nixDatabase = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        example = false;
        description = ''
          Build a Nix database for the store the guest sees, and put it on
          the root image.

          Turning this off leaves a guest whose `/nix/store` is full of
          paths that Nix in there calls invalid.
        '';
      };

      loader = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        internal = true;
        default =
          if config.vivarium.nixDatabase.enable then "${config.nix.package.out}/bin/nix-store" else null;
        defaultText = lib.literalExpression ''"''${config.nix.package.out}/bin/nix-store"'';
        description = ''
          The `nix-store` the runner calls in the guest to register a path
          after boot (`add_closure`). `null` is a guest with no Nix
          database: the runner adds the path to its store view only.
        '';
      };

      extraRoots = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
        example = lib.literalExpression ''[ "''${pkgs.hello}" ]'';
        description = ''
          Store paths to register beyond the guest's own system closure.

          Each one becomes a dependency of the root image, so an edit to
          one rebuilds it. A path a test changes often, such as a source
          tree, belongs in `vivarium.lateClosure`.
        '';
      };
    };

    lateClosure = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      example = lib.literalExpression ''[ "''${./tests}" ]'';
      description = ''
        Store paths the runner adds to the guest's store view, and
        registers in its Nix database, once the guest is up.

        `mkTest`'s `settings` are data: a path they name reaches a guest
        only through this list or `add_closure`. Unlike
        `nixDatabase.extraRoots`, these paths are not in the root image,
        so an edit to one rebuilds a closureInfo and the run's spec, not
        the guest.

        A guest with no Nix database (a cloud image without
        `writableStore`) sees the paths and does not register them.
      '';
    };

    requires = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      example = [ "cache" ];
      description = ''
        Guests this one cannot boot without, by name in `nodes`. A run
        given `--only` boots only the guests its phases need, and these
        with them. A full run boots every guest anyway.

        The recipe that adds the dependency sets it: the `cache` recipe
        sets it on every other guest, which waits for the cache at boot.
      '';
    };

    configurations = lib.mkOption {
      type = lib.types.attrsOf lib.types.deferredModule;
      default = { };
      example = lib.literalExpression ''
        { pynixd = { services.pynixd.enable = true; }; }
      '';
      description = ''
        Configurations this guest can switch to while it runs, by name.

        Each one is this guest plus the module, through `extendModules`, so
        it keeps the hostname, the segment and the backend. Its system is in
        the guest's Nix database, and a phase switches with
        `await vm.switch_to("pynixd")`, or back with `vm.switch_to()`.

        Evaluated here, on the host: the guest has no nixpkgs and no
        network to build one with.
      '';
    };

    python.packages = lib.mkOption {
      type = lib.types.listOf lib.types.package;
      default = [ ];
      example = lib.literalExpression "[ pkgs.python3Packages.pyroute2 ]";
      description = ''
        Python packages, on the host, that a phase needs to drive this
        guest. They go into the run's venv beside the run's own
        `python.packages`, and the type check reads them too.

        The module that gives a guest its kind sets this, so a test that
        uses the guest needs no import list of its own.
      '';
    };

    launch = lib.mkOption {
      type = lib.types.nullOr (
        lib.types.submodule {
          options = {
            backend = lib.mkOption {
              type = lib.types.str;
              description = "The backend that reads `config`.";
            };
            config = lib.mkOption {
              type = lib.types.attrsOf lib.types.anything;
              default = { };
              description = ''
                What the backend needs to start this guest: its tool paths
                and parameters. The backend's Python class validates it and
                refuses a field it does not know.
              '';
            };
          };
        }
      );
      default = null;
      internal = true;
      description = ''
        How the backend starts this guest. The backend's own module writes
        it; a test does not.
      '';
    };

    boot = lib.mkOption {
      type = lib.types.nullOr (
        lib.types.submodule {
          options = {
            system = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = ''
                The NixOS system to boot. Its `init` is the guest's PID 1:
                on the kernel's command line, or exec'd by a container.
                Null for a guest kind whose `kernel.cmdline` names its own
                init.
              '';
            };
            init = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = ''
                PID 1 of a guest kind with its own init, for a backend with
                no kernel command line to name it: a container execs it.
                Null: the init of `system`.
              '';
            };
            kernel = lib.mkOption {
              type = lib.types.nullOr (
                lib.types.submodule {
                  options = {
                    image = lib.mkOption {
                      type = lib.types.str;
                      description = "The kernel, as a bootloader names it: a bzImage on x86_64.";
                    };
                    vmlinux = lib.mkOption {
                      type = lib.types.nullOr lib.types.str;
                      default = null;
                      description = "The same kernel as an ELF, for a backend that loads only that (krun).";
                    };
                    initrd = lib.mkOption {
                      type = lib.types.nullOr lib.types.str;
                      default = null;
                      description = "Null when the kernel mounts the root itself.";
                    };
                    cmdline = lib.mkOption {
                      type = lib.types.str;
                      description = "The kernel's parameters. The runner adds `init=` from `system`.";
                    };
                    smp = lib.mkOption {
                      type = lib.types.bool;
                      default = false;
                      description = "A UML kernel built with SMP: the runner adds `ncpus=` from `cpus`.";
                    };
                  };
                }
              );
              default = null;
              description = ''
                A kernel the backend loads itself. With `firmware` too, it
                boots the first system only, and the bootloader on the ESP
                boots each one after.
              '';
            };
            firmware = lib.mkOption {
              type = lib.types.nullOr (
                lib.types.submodule {
                  options = {
                    code = lib.mkOption {
                      type = lib.types.str;
                      description = "The firmware image, read-only.";
                    };
                    variables = lib.mkOption {
                      type = lib.types.str;
                      description = "The variable store's first state. The run keeps a copy across reboots.";
                    };
                    esp = lib.mkOption {
                      type = lib.types.str;
                      description = "The EFI system partition's image.";
                    };
                    smm = lib.mkOption {
                      type = lib.types.bool;
                      default = false;
                      description = "The firmware needs System Management Mode and a secure variable store, as Secure Boot firmware does.";
                    };
                  };
                }
              );
              default = null;
              description = "UEFI firmware, for a guest that boots through its own bootloader.";
            };
            root = lib.mkOption {
              type = lib.types.nullOr (
                lib.types.submodule {
                  options = {
                    format = lib.mkOption {
                      type = lib.types.enum [
                        "raw"
                        "qcow2"
                        "squashfs"
                      ];
                      default = "raw";
                      description = "How `vivarium.rootImage` is stored. A squashfs is read-only: the kind's initrd overlays it.";
                    };
                    partition = lib.mkOption {
                      type = lib.types.nullOr lib.types.ints.positive;
                      default = null;
                      description = "The partition that holds the root filesystem. Null when the kind's initrd or bootloader finds the root.";
                    };
                  };
                }
              );
              default = null;
              description = ''
                A guest kind's own root image, not one vivarium built: no
                store, and no vivarium init in it unless the kind adds one.
                With no `kernel`, the image's own bootloader boots it.
              '';
            };
          };
        }
      );
      default = null;
      internal = true;
      description = ''
        What this guest boots, the same for every backend. The backend's
        module and the guest kind's module write it; a test does not.
      '';
    };

    control = {
      kind = lib.mkOption {
        type = lib.types.str;
        default = "agent";
        description = ''
          How the host drives this guest: `agent`, `none` (the console's
          `ready` line says the guest is up, and nothing drives it), or the
          name of a console dialect in the `vivarium.controls` entry
          points, such as `routeros`.
        '';
      };
      config = lib.mkOption {
        type = lib.types.attrsOf lib.types.anything;
        default = { };
        description = ''
          What the control kind needs. Its Python owner validates it and
          refuses a field it does not know.
        '';
      };
    };

    kind = lib.mkOption {
      type = lib.types.str;
      default = "nixos";
      internal = true;
      description = ''
        What runs in this guest: `nixos`, this evaluation's system, or the
        name of the guest kind whose module replaces it, such as
        `routeros`. Two kinds on one guest conflict here.
      '';
    };

    rootImage = lib.mkOption {
      type = lib.types.path;
      default = config.system.build.vivariumRootImage;
      defaultText = lib.literalExpression "config.system.build.vivariumRootImage";
      internal = true;
      description = "The disk the guest boots. A guest kind sets its own.";
    };

    closure = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = config.system.build.vivariumNixRegistration;
      defaultText = lib.literalExpression "config.system.build.vivariumNixRegistration";
      internal = true;
      description = ''
        A closureInfo of what the guest sees of the store, or null for a
        guest that sees none of it. The runner builds the store view from
        its `store-paths`.
      '';
    };

    requiredSystemFeatures = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      internal = true;
      description = ''
        What the Nix daemon must give the run's derivation for this guest,
        such as `kvm`. The backend's module adds to it.
      '';
    };

    interfaces = lib.mkOption {
      type = lib.types.attrsOf interfaceType;
      default = { };
      example = lib.literalExpression ''
        {
          # "uplink" is the interface name in the guest; "leaf1-spine1" is
          # the cable it is plugged into, shared with the peer's end.
          uplink = { segment = "leaf1-spine1"; };
          servers = { segment = "rack1"; addresses = [ "10.1.0.1/24" ]; };
        }
      '';
      description = ''
        The guest's links to Ethernet segments, by interface name: the
        attribute name is the interface's name inside the guest, on every
        backend.  So a test, or a router's configuration, names the link
        it means.  Each peer's address is in /etc/hosts as
        `<host>.<segment>`.

        `vec0` is the uplink and not one of these.  Names are at most 15
        characters, and no `vecN` but `vec1`, which `lan` defines.
      '';
    };

    uplink.segment = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "mgmt";
      description = ''
        The Ethernet segment the uplink (`vec0`) joins instead of the
        egress: an out-of-band management network that a peer serves with
        DHCP (nixidae/nixidae#958; `checks.oob`). The guest leases its
        management address there. It then has no egress, and so no
        forwards.
      '';
    };

    uplink.proxy = lib.mkOption {
      type = lib.types.enum [
        "router"
        "vsock"
      ];
      # Not by `uplink.segment`: a routed guest's segment default reads this.
      default = if config.vivarium.kind == "nixos" then "vsock" else "router";
      defaultText = lib.literalMD "`vsock` for a NixOS guest, else `router`; a kind may set its own";
      description = ''
        What serves the uplink (`vec0`).

        A guest kind that cannot run the relay sits behind the run's
        router. A dinix guest in a container runs it as dinix services.
        A run that sets `router.enable = false` and holds a guest behind
        the router with an uplink fails to evaluate.

        An `uplink.segment` takes precedence over `vsock`.

        `router` is the run's router guest (`router.enable` in `mkTest`,
        which sets this on every guest): `vec0` is a segment to it, and the
        guest leases its own address, `10.0.2.(15 + vivarium.index)`.

        `vsock` is the router's data path inside the guest, with no router
        guest: the relay runs in a network namespace of its own, behind a
        veth pair whose guest end is `vec0`, and reaches an egress on the
        host over vsock, or over unix sockets in a container. The guest has
        the uplink's fixed addresses (nix/uplink.nix).
      '';
    };

    uplink.wantsRouter = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Whether this guest gives its run a router guest when the run
        leaves `router.enable` null (nixidae/nixidae#1521). Every guest of
        the run then goes behind the router. A kind sets it when `vsock`
        cannot serve the guest and the guest is measured to lease `vec0`
        by DHCP, unless `uplink.segment` puts the uplink elsewhere: a
        cloud image (`vivarium.kinds.image`) does.

        The run reads it from an evaluation of the guest without a
        router, where `uplink.proxy` and `uplink.segment` have the values
        the guest gives them.
      '';
    };

    segments = lib.mkOption {
      internal = true;
      type = lib.types.attrsOf (import ./segment.nix lib);
      default = { };
      description = "The run's `segments`, which `mkTest` gives every guest.";
    };

    nics = lib.mkOption {
      internal = true;
      readOnly = true;
      description = "`interfaces` in NIC order, each with its NIC number, MAC and MTU.";
    };

    uplinkMac = lib.mkOption {
      internal = true;
      readOnly = true;
      type = lib.types.str;
      description = ''
        The uplink's (`vec0`) MAC, matching the runner's `spec.mac(0)`
        (lowercase). A peer that must name this guest by its uplink MAC --
        a DHCP reservation, a VyOS link rename -- reads it here rather than
        spelling the scheme out again.
      '';
    };

    lan = {
      network = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "lan";
        description = ''
          Shorthand for `interfaces.vec1.segment`.
          Name of an Ethernet segment to join on `vec1`.  Every machine
          in a test naming the same segment is wired together; the host
          runner creates the sockets.  Null leaves the guest with only
          its uplink.
        '';
      };

      address = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "192.168.99.2/24";
        description = ''
          Static address and prefix for `vec1`. Only a segment with a
          `router` has a DHCP server, so on any other one each guest that
          talks to a peer needs an address here.
        '';
      };

      link = lib.mkOption {
        type = import ./link-type.nix lib;
        default = { };
        example = {
          delay = "50ms";
        };
        description = "Shorthand for `interfaces.vec1.link`.";
      };
    };
  };

  config = {
    # `mkNode` passes the host's; an evaluation without it runs on the
    # system it builds for.
    _module.args.hostPkgs = lib.mkDefault pkgs;

    vivarium.backendNames = [ "uml" ];

    vivarium.interfaces.vec1 = lib.mkIf (config.vivarium.lan.network != null) {
      segment = config.vivarium.lan.network;
      inherit (config.vivarium.lan) link;
      addresses = lib.optional (config.vivarium.lan.address != null) config.vivarium.lan.address;
    };
    vivarium.nics =
      nicsOf config.vivarium.interfaces config.vivarium.index config.vivarium.mtu
        config.vivarium.segments;
    vivarium.uplinkMac = lib.toLower "52:54:00:12:00:${hex config.vivarium.index}";

    # Under mkIf, so a guest on another backend never names the kernel:
    # naming it is what builds it, and that is half an hour the first time.
    vivarium.launch = lib.mkIf (config.vivarium.backend == "uml") {
      backend = "uml";
      config = { inherit (tools) enosys; };
    };
    # The guest runs as the UML kernel, whatever its kind. UML boots the
    # NixOS image through its own /init: see modules/image.nix.
    vivarium.boot = lib.mkIf (config.vivarium.backend == "uml") {
      system = lib.mkIf (config.vivarium.kind == "nixos") "${config.system.build.toplevel}";
      kernel = {
        image = lib.mkDefault "${config.system.build.umlKernel}/linux";
        cmdline = lib.mkDefault (
          lib.concatStringsSep " " (
            lib.optional (
              config.vivarium.uml.speed.spin != null
            ) "seccomp_spin=${toString config.vivarium.uml.speed.spin}"
            ++ lib.optional (
              config.vivarium.uml.speed.prefault != null
            ) "prefault=${config.vivarium.uml.speed.prefault}"
          )
        );
        # The runner turns this into `ncpus=` from the resolved `cpus`.
        smp = config.vivarium.uml.smp;
      };
    };

    warnings =
      lib.optional
        (config.vivarium.backend == "uml" && !config.vivarium.uml.smp && config.vivarium.cpus != 1)
        "vivarium: ${config.networking.hostName} sets vivarium.cpus, but its UML kernel is uniprocessor and the guest gets one processor. Set vivarium.uml.smp = true for an SMP kernel: about 3x on 4 parallel jobs at 4 processors, about 2x slower on serial work.";

    vivarium.nixDatabase.extraRoots = map toString (
      lib.attrValues config.system.build.vivariumConfigurations
    );

    assertions = [
      {
        assertion = config.vivarium.uml.smp -> config.vivarium.seccomp != "off";
        message = "vivarium: ${config.networking.hostName} sets vivarium.uml.smp with vivarium.seccomp = \"off\"; UML refuses SMP under the ptrace userspace (\"SMP is not supported with PTRACE userspace\").";
      }
      {
        assertion =
          (config.vivarium.uml.speed.spin != null || config.vivarium.uml.speed.prefault != null)
          -> config.vivarium.uml.speed.enable;
        message = "vivarium: ${config.networking.hostName} sets vivarium.uml.speed.spin or .prefault, which only the patched kernel reads; set vivarium.uml.speed.enable = true.";
      }
      {
        assertion = config.vivarium.lan.address != null -> config.vivarium.lan.network != null;
        message = "vivarium.lan.address is set but vivarium.lan.network is not, so nothing would be wired to vec1.";
      }
      {
        assertion =
          config.vivarium.uplink.segment != null
          -> (config.vivarium.segments.${config.vivarium.uplink.segment}.mtu or null) == null;
        message = "segments.${toString config.vivarium.uplink.segment}.mtu: this guest's uplink joins the segment, and an uplink takes vivarium.mtu; leave the segment's mtu null.";
      }
      {
        assertion = lib.all (
          name:
          lib.stringLength name <= 15
          && name != "lo"
          && (name == "vec1" || builtins.match "vec[0-9]+" name == null)
        ) (lib.attrNames config.vivarium.interfaces);
        message = "vivarium.interfaces: a name is at most 15 characters, not lo, and no vecN but vec1.";
      }
      {
        assertion =
          let
            segments = map (one: one.segment) (lib.attrValues config.vivarium.interfaces);
          in
          segments == lib.unique segments;
        message = "vivarium.interfaces: two interfaces of one guest on one segment.";
      }
      {
        assertion =
          config.vivarium.nestedVirtualization
          -> lib.elem config.vivarium.backend [
            "qemu"
            "krun"
            "container"
          ];
        message = ''
          vivarium.nestedVirtualization needs `backend = "qemu"`, "krun" or
          "container": a ${config.vivarium.backend} guest has no virtual CPU
          to expose vmx or svm on, and no host /dev/kvm to share.
        '';
      }
      {
        assertion = config.vivarium.efi -> config.vivarium.backend == "qemu";
        message = ''
          vivarium.efi needs `backend = "qemu"`: OVMF is QEMU's firmware, and a
          ${config.vivarium.backend} guest boots without firmware.
        '';
      }
      {
        assertion =
          config.vivarium.tpm.enable -> config.vivarium.backend == "qemu" && config.vivarium.kind == "nixos";
        message = "vivarium.tpm needs `backend = \"qemu\"` and a NixOS guest: swtpm is a QEMU device.";
      }
      {
        assertion =
          config.vivarium.disks != [ ]
          -> config.vivarium.backend == "qemu" && config.vivarium.kind == "nixos";
        message = "vivarium.disks needs `backend = \"qemu\"` and a NixOS guest.";
      }
      {
        assertion =
          let
            names = map (disk: disk.name) config.vivarium.disks;
          in
          names == lib.unique names;
        message = "vivarium.disks: two disks of one guest with one name.";
      }
      {
        assertion = config.vivarium.secureBoot -> config.vivarium.efi;
        message = "vivarium.secureBoot needs vivarium.efi: Secure Boot is a property of the firmware.";
      }
      {
        assertion =
          with config.vivarium.display;
          touch || mouse || gpu || ppi != null || capture != null -> enable;
        message = "vivarium.display.{touch,mouse,gpu,ppi,capture} need vivarium.display.enable: without it the guest has no screen.";
      }
      {
        assertion = !(config.vivarium.display.touch && config.vivarium.display.mouse);
        message = ''
          vivarium.display.touch and vivarium.display.mouse cannot both be on: QEMU
          gives a button to one of the two, and does not say which.
        '';
      }
      {
        assertion = config.vivarium.display.gpu -> config.vivarium.display.capture != null;
        message = ''
          vivarium.display.gpu needs vivarium.display.capture: QEMU cannot read a
          frame that the host's GPU drew, so the guest must take the pictures.
        '';
      }
      {
        assertion =
          config.vivarium.display.enable
          -> config.vivarium.backend == "qemu" && config.vivarium.kind == "nixos";
        message = ''
          vivarium.display needs `backend = "qemu"` and a NixOS guest: the screen
          and the input devices are QEMU's, and a ${config.vivarium.backend} guest of
          kind ${config.vivarium.kind} has neither.
        '';
      }
    ];

    # The UML kernel is built from the same source as the guest's own
    # kernel package, so the two always agree on module versions.
    system.build = {
      vivariumAgentPackage = pkgs.callPackage ../pkgs/vivarium-agent {
        dinit-client = pkgs.callPackage "${sources.dinix}/dinit-client/package.nix" { doCheck = false; };
      };

      vivariumConfigurations = lib.mapAttrs (
        _: module: (extendModules { modules = [ module ]; }).config.system.build.toplevel
      ) config.vivarium.configurations;

      /*
        What the guest tells Nix about the store it can see -- see
        `vivarium.nixDatabase`.

        Here rather than in guest.nix on purpose. A `closureInfo` over
        `toplevel` cannot be named by anything inside `toplevel`, and a
        systemd unit is inside it; `system.build` is downstream of the
        system and nothing is built from it, so this is where the cycle
        breaks.

        Naming the roots is also what puts them in the build sandbox. A
        path Nix has been told about and cannot open is worse than one it
        does not know.

        Nothing reads this at run time; `vivariumNixDatabase` below turns it
        into the database the guest boots with.
      */
      vivariumNixRegistration = pkgs.closureInfo {
        rootPaths = [ config.system.build.toplevel ] ++ config.vivarium.nixDatabase.extraRoots;
      };

      /*
        The guest's Nix database, built here rather than loaded at boot.

        It goes on the root image under `/nix-state`, which guest.nix
        binds onto `/nix/var`, so the database is in place before anything
        runs and a guest cannot come up with an empty one.

        `config.nix.package` and not `pkgs.nix`: the file carries a schema
        version, and the Nix that reads it is the guest's.

        Three steps here are not tidiness. Each one is a bug that nixpkgs'
        `dockerTools.mkDbExtraCommand` or nix2container's
        `makeNixDatabase` hit first, and they are worth keeping in this
        order:

          * `USER` must be set, because Nix asks the environment who it is
            and fails unhelpfully when nothing answers;
          * the dump does not carry `db/schema`, and without that file Nix
            takes the store for a new one and concurrent processes race to
            initialise it;
          * `sqlite3` leaves the file in `delete` journal mode while Nix
            switches to WAL on open -- and that switch takes an exclusive
            lock, so two openers at once get `database is busy`.

        Dumping and re-importing rather than shipping the file `--load-db`
        wrote is what makes the output the same for the same closure,
        whatever order the inserts happened in.
      */
      vivariumNixDatabase =
        pkgs.runCommand "vivarium-nix-database"
          {
            nativeBuildInputs = [
              config.nix.package
              pkgs.sqlite
            ];
          }
          ''
            export USER=nobody
            export NIX_REMOTE="local?root=$PWD"
            nix-store --load-db < ${config.system.build.vivariumNixRegistration}/registration

            # A build gets no clock, so give every path the same time rather
            # than whatever this one happened to run at.
            sqlite3 nix/var/nix/db/db.sqlite 'UPDATE ValidPaths SET registrationTime = 0'
            sqlite3 nix/var/nix/db/db.sqlite '.dump' > db.dump

            mkdir -p $out
            sqlite3 $out/db.sqlite '.read db.dump'
            cp nix/var/nix/db/schema $out/schema
            sqlite3 $out/db.sqlite 'pragma journal_mode = wal' > /dev/null
          '';
    }
    # Only under the UML backend, because the kernel is half an hour the
    # first time and a QEMU guest has no use for it. `system.build` is an
    # attribute set, not options, so this is optionalAttrs rather than
    # mkIf -- an attribute that is not defined cannot be evaluated by
    # accident, which is the point.
    // lib.optionalAttrs (config.vivarium.backend == "uml") {
      umlKernel = pkgs.callPackage ../pkgs/uml-kernel {
        inherit (config.boot.kernelPackages.kernel) src version modDirVersion;
        inherit (config.vivarium.uml) smp;
        speed = config.vivarium.uml.speed.enable;
      };
    };
  };
}
