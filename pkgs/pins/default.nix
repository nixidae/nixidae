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
        ${lib.getExe program} --help > /dev/null
        cd ${tests}
        PYTHONPATH=. pytest -p no:cacheprovider .
        touch $out
      '';
  program = writers.writePython3Bin "pins" {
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
    # Lines run to 120 characters. The list takes the place of pycodestyle's own, which holds the other two:
    # ruff's formatter writes both.
    flakeIgnore = [
      "E501"
      "E704"
      "W503"
    ];
  } ./pins.py;
in
program.overrideAttrs (old: {
  passthru = (old.passthru or { }) // {
    inherit test;
  };
})
