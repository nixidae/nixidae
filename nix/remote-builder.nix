# The remote store that nixidae's CI builds on and substitutes from: pynixd on
# dynhetz, croshome `hosts/dynhetz/pynixd.nix`. The values of ghanix's job option
# `remoteBuilder`; nix/ci.nix gives them to every job that installs Nix.
#
# A run by anyone else, or with no secret, builds on the runner alone.
# `github-actions[bot]` is the actor of a run that `pins` dispatches with
# the run's own token (.github/workflows/pins.yml).
{
  uri = "ssh-ng://gha@37.27.129.237:2234";
  # `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAtGLJv5RjzUuOGWnsaTREsnAj6xVppAnegaXWfkJHHl`,
  # /var/lib/pynixd-ssh/ssh_host_ed25519_key.pub on dynhetz.
  hostKey = "c3NoLWVkMjU1MTkgQUFBQUMzTnphQzFsWkRJMU5URTVBQUFBSUF0R0xKdjVSanpVdU9HV25zYVRSRXNuQWo2eFZwcEFuZWdhWFdma0pISGw=";
  secret = "PYNIXD_BUILDER_KEY";
  actors = [
    "Lillecarl"
    "github-actions[bot]"
  ];
  # What dynhetz's local store declares, less `nixos-test`: builds go to
  # dynhetz's CPU, and tests stay on the runner's memory. A vivarium guest
  # run prefers a local build anyway (vivarium/lib.nix, `attempt`); `kvm`
  # and `uid-range` send the builds that need them, such as disk images.
  supportedFeatures = [
    "benchmark"
    "big-parallel"
    "kvm"
    "recursive-nix"
    "uid-range"
  ];
}
