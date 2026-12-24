# Does the agent start, stop and restart a unit over D-Bus, and say its
# main process? A start returns once systemd queued it, so a service that
# never finishes starting does not hold the caller.
{ mkTest, pkgs, ... }:
mkTest {
  name = "agent-units";
  backend = "qemu";
  nodes.one = {
    systemd.services.sleeper = {
      serviceConfig = {
        ExecStart = "${pkgs.coreutils}/bin/sleep infinity";
        ExecReload = "${pkgs.coreutils}/bin/touch /run/sleeper-reloaded";
      };
    };
    # Never sends READY=1, as a pynixd standby that waits for its lease.
    systemd.services.waiter = {
      serviceConfig = {
        Type = "notify";
        ExecStart = "${pkgs.coreutils}/bin/sleep infinity";
        TimeoutStartSec = "infinity";
      };
    };
  };
  phases.units = {
    script = ../agent-units.py;
    after = [ "boot" ];
  };
}
