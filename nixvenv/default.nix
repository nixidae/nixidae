# nixvenv -- a real Python venv from nixpkgs packages, with no PYTHONPATH.
#
# nixpkgs hands packages to an interpreter through PYTHONPATH, and a tool that
# reads that variable sees a different world from the interpreter: zuban took a
# `typing_extensions.py` there for its own stub (nixidae/nixidae#1046). A venv
# is what Python itself means by "these packages", so every tool agrees.
#
# Usage:
#   inherit ((import sources.nixvenv { inherit pkgs; }).lib) nixvenv;
#   nixvenv { python = pkgs.python3; packages = ps: [ ps.anyio ]; }
#
# `ps` builds pyproject.nix package sets from nixpkgs (python-set.nix), and
# `mkApp` turns one package of such a set into a release application
# (mk-app.nix). Both need `sources` for pyproject.nix:
#   inherit ((import sources.nixvenv { inherit pkgs sources; }).lib) ps mkApp;
{
  pkgs,
  sources ? null,
}:
let
  nixvenv = pkgs.callPackage ./nixvenv.nix { };
  pyproject-nix =
    if sources == null then
      throw "nixvenv: `ps` and `mkApp` need `sources`, for pyproject.nix"
    else
      import sources.pyproject-nix { inherit (pkgs) lib; };
  ps = pkgs.callPackage ./python-set.nix { inherit pyproject-nix; };
  mkApp = pkgs.callPackage ./mk-app.nix {
    pyprojectUtil = pkgs.callPackage pyproject-nix.build.util { };
  };
in
{
  packages = { };
  lib = {
    inherit nixvenv ps mkApp;
    # The script `mkApp` runs for `completions = true`. A project's own tests
    # can run it as the build does.
    completionRenderer = ./render-completions.py;
  };
  nixosModules = { };
  easykubenixModules = { };
  checks = pkgs.callPackages ./checks.nix { inherit nixvenv; };
  docs.default = pkgs.python3Packages.callPackage ./nix/docs.nix { inherit nixvenv; };
  ciTestWorkflows.tests = import ./ci/workflows/tests.nix;
}
