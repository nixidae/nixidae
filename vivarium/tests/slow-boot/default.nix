/*
  Does a boot that takes too long say what it waited for? A guest with a
  service whose start never ends, and a `vivarium.startupTimeout` of a few
  seconds. nixidae/nixidae#2236.

  tests/slow-boot-dinix calls it with a guest whose init is dinit.
*/
{
  pkgs,
  mkTest,
  checkScript,
  name ? "slow-boot",
  backend ? "uml",
  unit ? "hangs.service",
  guest ? hangs: {
    systemd.services.hangs = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        Type = "oneshot";
        ExecStart = hangs;
        TimeoutStartSec = "infinity";
      };
    };
    # Its job waits its turn: the error must not name it.
    systemd.services.waits = {
      wantedBy = [ "multi-user.target" ];
      after = [ "hangs.service" ];
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${pkgs.coreutils}/bin/true";
      };
    };
  },
  ...
}:
let
  # A reader of a fifo that nobody opens for writing.
  hangs = pkgs.writeShellScript "hangs" ''
    ${pkgs.coreutils}/bin/mkfifo /run/never
    exec ${pkgs.coreutils}/bin/cat /run/never
  '';
  run = mkTest {
    inherit name backend;
    nodes.one = {
      imports = [ (guest "${hangs}") ];
      vivarium.startupTimeout = 5;
    };
  };
in
pkgs.runCommand "vivarium-check-${name}"
  {
    passthru = {
      session = run;
      # CI keeps it when the check is red.
      inherit (run) attempt;
    };
  }
  ''
    ${pkgs.python3.interpreter} ${checkScript "slow_boot.py"} ${run.attempt} ${unit}
    touch $out
  ''
