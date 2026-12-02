# Moves the nixpkgs and Nix master pins every day, and lands them when every
# daily workflow passes on them. `pins.py` says how; .github/workflows/pins.yml
# runs it. It runs the caller's nix, as lock-subtrees does.
{
  lib,
  writers,
  git,
  gh,
  lock-subtrees,
}:
writers.writePython3Bin "pins" {
  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [
      git
      gh
      lock-subtrees
    ])
  ];
  # Lines run to 120 characters.
  flakeIgnore = [ "E501" ];
} ./pins.py
