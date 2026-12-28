# The systemd units that run the vivarium agent and the journal stream
# on a guest that is not NixOS, from the store, through the guest's own
# systemd and journalctl. image-guest.nix and vyos-guest.nix install them.
{
  lib,
  pkgs,
  agent,
}:
let
  journalctl = "${pkgs.systemd}/bin/journalctl";
  # What the agent's commands find on PATH: the distribution's own.
  guestPath = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin";
in
pkgs.linkFarm "vivarium-image-units" {
  "vivarium-agent.service" = pkgs.writeText "vivarium-agent.service" ''
    [Unit]
    Description=Host control channel on /dev/ttyS0
    After=dev-ttyS0.device vivarium-journal.service

    [Service]
    Environment=VIVARIUM_AGENT_DEVICE=/dev/ttyS0
    Environment=VIVARIUM_GUEST_PATH=${guestPath}
    ExecStart=${lib.getExe agent}
    StandardOutput=journal+console
    StandardError=journal+console
  '';
  # As guest.nix's. The store's journalctl, because the distributions' own
  # does not know --synchronize-on-exit (systemd 258). A journald older than
  # that refuses its request, and `ExecStop` makes one that it takes.
  # `append:`, because systemd opens the file for each command of the unit:
  # with `truncate:`, `ExecStop` empties it under the follower.
  "vivarium-journal.service" = pkgs.writeText "vivarium-journal.service" ''
    [Unit]
    Description=Stream the journal to the host
    DefaultDependencies=no
    RequiresMountsFor=/artifacts /nix
    After=systemd-journald.service systemd-journal-flush.service
    Before=sysinit.target shutdown.target
    Conflicts=shutdown.target

    [Service]
    ExecStartPre=${lib.getExe' pkgs.coreutils "truncate"} --size=0 /artifacts/journal.jsonl
    ExecStart=${journalctl} --follow --synchronize-on-exit=yes --no-tail --boot --output=json --output-fields=MESSAGE,PRIORITY,_SYSTEMD_UNIT,SYSLOG_IDENTIFIER,_PID,_TRANSPORT
    ExecStop=-${journalctl} --sync
    StandardOutput=append:/artifacts/journal.jsonl
    StandardError=journal
    TimeoutStopSec=3
  '';
}
