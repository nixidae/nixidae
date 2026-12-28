# Moves the nixpkgs and Nix master pins and the CI actions every day, and lands
# them when every daily workflow passes on them. `pins.py` says how, and
# `actions.py` which release an action takes; .github/workflows/pins.yml runs
# it. It runs the caller's nix, as lock-subtrees does.
{
  lib,
  runCommand,
  python3,
  writers,
  git,
  gh,
  lock-subtrees,
}:
let
  # A script of `writePython3Bin` is one file, so the modules come by path.
  modules = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./actions.py
      ./vyos.py
    ];
  };
  tests = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.fileFilter (file: file.hasExt "py") ./.;
  };
  test =
    runCommand "pins-tests" { nativeBuildInputs = [ (python3.withPackages (ps: [ ps.pytest ])) ]; }
      ''
        cd ${tests}
        PYTHONPATH=. pytest -p no:cacheprovider .
        touch $out
      '';
in
(writers.writePython3Bin "pins" {
  makeWrapperArgs = [
    "--set"
    "PYTHONPATH"
    "${modules}"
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
} ./pins.py).overrideAttrs
  (old: {
    passthru = (old.passthru or { }) // {
      inherit test;
    };
  })
