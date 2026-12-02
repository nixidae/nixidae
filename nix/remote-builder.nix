# The remote store that nixidae's CI builds on and substitutes from: pynixd on
# dynhetz, croshome `hosts/dynhetz/pynixd.nix`. The arguments of ghanix's
# `steps.remoteBuilder`; nix/ci.nix puts that step into every source workflow.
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
  # What dynhetz's local store declares. `kvm`, `nixos-test` and `uid-range`
  # send a sandboxed guest test (vivarium's `featuresFor`) there too: the
  # runner's CPU, not its memory, is what slows a guest run.
  supportedFeatures = [
    "benchmark"
    "big-parallel"
    "kvm"
    "nixos-test"
    "recursive-nix"
    "uid-range"
  ];
}
