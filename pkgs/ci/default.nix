# Runs a source's CI on any commit through a `ci/` branch, and sweeps the
# branches a run left behind. `ci.py` says how. `ci run` calls the caller's
# pyjj and jj: it acts on the caller's workspace.
{
  lib,
  writers,
  python3Packages,
  gh,
}:
writers.writePython3Bin "ci" {
  libraries = [ python3Packages.pyyaml ];
  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [ gh ])
  ];
  # Lines run to 120 characters.
  flakeIgnore = [ "E501" ];
} ./ci.py
