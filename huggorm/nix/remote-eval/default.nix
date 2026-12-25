/**
  Remote evaluation across two machines (nixidae/nixidae#738).

  `server` runs `huggorm.server --stdio --experimental-callbacks` under
  sshd. `client` holds a project tree on its own disk, opens SSH to the
  server and mounts the tree with `EvalState.mount`. Every file the
  evaluator reads crosses the connection as a callback.

  The tree is in the client's store view only, so a read that escapes to
  the server's disk fails instead of passing by accident.

  `clientLink` is the client's cable on the LAN, a `vivarium.lan.link`:
  each phase measures at that one condition, and `links.nix` names the
  conditions. Only the client's cable, so its `send` and `receive` are
  the client's upload and download, and a round trip is twice its delay.
  QEMU by default: UML timings mislead.

      nix run --file . internal.remote-eval.driver -- --out DIR
      nix run --file . internal.remote-eval-links.home.driver -- --out DIR --only git
*/
{
  lib,
  pkgs,
  vivarium,
  nixvenv,
  python3,
  huggorm,
  huggorm-bindings,
  huggorm-generated,
  # The condition's name, for the rows each phase prints.
  linkName ? "lan",
  clientLink ? { },
}:
let
  venv = nixvenv {
    python = python3;
    packages =
      _:
      [
        huggorm-bindings
        huggorm-generated
        huggorm
      ]
      ++ huggorm.optional-dependencies.ssh;
    executables = [ "python3" ];
  };

  python = "${venv}/bin/python3";
  socket = "/run/huggorm/eval.sock";
  listenPort = 2222;

  lan = address: {
    vivarium.lan = {
      network = "remote-eval";
      inherit address;
    };
  };
in
vivarium.mkTest {
  name = "huggorm-remote-eval" + lib.optionalString (clientLink != { }) "-${linkName}";
  backend = "qemu";
  # A shaped link's rate counts whole frames, and vivarium's default MTU
  # is 65000: one frame takes 0.52 s at 1mbit.
  segments = lib.optionalAttrs (clientLink != { }) { remote-eval.mtu = 1500; };
  phases = {
    test = {
      script = ./test.py;
      after = [ "boot" ];
    };
    warm = {
      script = ./warm-test.py;
      after = [ "test" ];
    };
    latency = {
      script = ./latency-test.py;
      after = [ "warm" ];
    };
    git = {
      script = ./git-test.py;
      after = [ "test" ];
    };
    nixpkgs = {
      script = ./nixpkgs-test.py;
      after = [ "test" ];
    };
    unread = {
      script = ./unread-test.py;
      after = [ "boot" ];
      nodes = [
        "server"
        "client"
      ];
    };
    crowd = {
      script = ./crowd-test.py;
      # Not beside `unread`: both fill the server that they share.
      after = [ "unread" ];
      nodes = [
        "server"
        "client"
      ];
    };
    ship = {
      script = ./ship-test.py;
      after = [ "boot" ];
      nodes = [
        "bare"
        "client"
      ];
    };
  };
  nodes = {
    server = {
      imports = [ (lan "192.168.98.2/24") ];
      # vivarium's own sshd port is 4326; the client dials the usual one.
      services.openssh = {
        enable = true;
        ports = [ 22 ];
        # sshd ends a session whose client stops answering, so the warm
        # server sees its connection close: 3 × 2 s.
        settings = {
          ClientAliveInterval = 2;
          ClientAliveCountMax = 3;
        };
      };
      # The warm server: one process that outlives every connection.
      systemd.services.huggorm-server = {
        wantedBy = [ "multi-user.target" ];
        serviceConfig = {
          # Also on SSH itself, beside sshd: the client's key reaches
          # root's authorized_keys after boot, and the listener reads the
          # file at each connection.
          ExecStart = lib.concatStringsSep " " [
            "${python} -c 'from huggorm.server import main; main()' ${socket}"
            "--experimental-callbacks"
            "--ssh-listen 0.0.0.0:${toString listenPort}"
            "--ssh-host-key /var/lib/huggorm/host_key"
            "--ssh-authorized-keys /root/.ssh/authorized_keys"
          ];
          RuntimeDirectory = "huggorm";
          StateDirectory = "huggorm";
        };
      };
      networking.firewall.allowedTCPPorts = [ listenPort ];
      # git: a `git` flake input fetches with the git binary.
      environment.systemPackages = [
        venv
        pkgs.git
      ];
      # A project with flake inputs fetches them here, into the guest's
      # store, which lives in memory. Guest RAM is sparse, so the ceiling
      # costs nothing until a fetch touches it.
      vivarium.memory = "6144M";
      # Each derivation a NixOS system evaluates writes its .drv here.
      vivarium.diskSize = 4096;
      nix.settings.experimental-features = [
        "nix-command"
        "flakes"
      ];
    };
    # Nix and sshd, and nothing of huggorm: the client copies its closure.
    bare = {
      imports = [ (lan "192.168.98.4/24") ];
      services.openssh = {
        enable = true;
        ports = [ 22 ];
      };
      # Outside `trusted-users`: the daemon refuses its unsigned paths.
      users.users.plain = {
        isNormalUser = true;
        # A normal user's default shell; the guard's `sh -c` must pass it.
        shell = pkgs.fish;
      };
      programs.fish.enable = true;
      # The copy lands in the guest's in-memory store; RAM is sparse.
      vivarium.memory = "3072M";
    };
    client = {
      imports = [ (lan "192.168.98.3/24") ];
      vivarium.lan.link = clientLink;
      environment.systemPackages = [
        venv
        pkgs.git
      ];
      # The git phase serves the repository for the server to fetch.
      networking.firewall.allowedTCPPorts = [ 9418 ];
      # The client fetches its own work tree, as `fetchTree` does.
      nix.settings.experimental-features = [
        "nix-command"
        "flakes"
      ];
      vivarium.lateClosure = [
        "${./client.py}"
        "${./warm.py}"
        "${./unread.py}"
        "${./crowd.py}"
        "${./project}"
        "${pkgs.path}"
      ];
      # A nixpkgs work tree and its git index: 300 MB and more.
      vivarium.diskSize = 4096;
      # Describing that tree peaks at 305M in the client's processes, git
      # included, and a 512M guest ran out. RAM is sparse.
      vivarium.memory = "4096M";
    };
  };
  settings = {
    inherit
      python
      socket
      listenPort
      linkName
      ;
    client = "${./client.py}";
    warm = "${./warm.py}";
    unread = "${./unread.py}";
    crowd = "${./crowd.py}";
    # `server_options.DEFAULT_CONNECTION_LIMIT`.
    connectionLimit = 128;
    project = "${./project}";
    nixpkgs = "${pkgs.path}";
    server = "192.168.98.2";
    bare = "192.168.98.4";
    venv = "${venv}";
  };
}
