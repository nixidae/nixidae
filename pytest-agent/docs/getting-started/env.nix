{
  pkgs ? import <nixpkgs> { },
}:
let
  fetch = repo: builtins.fetchTarball "https://github.com/nixidae/${repo}/archive/main.tar.gz";
  python = pkgs.python3;
  nixvenv = import (fetch "nixvenv") {
    inherit pkgs;
    sources.pyproject-nix = builtins.fetchTarball "https://github.com/pyproject-nix/pyproject.nix/archive/HEAD.tar.gz";
  };
  inherit (nixvenv.lib) ps;
  pytest-agent = (import (fetch "pytest-agent") { inherit pkgs; }).lib;
  pythonSet = ps.mkPythonSet {
    inherit python;
    inherit (pytest-agent) overlay;
    nixpkgsRoots = [
      # What your own tests import.
      python.pkgs.httpx
    ]
    ++ ps.nixpkgsRootsFor {
      inherit python;
      projectRoots = [ pytest-agent.projectRoot ];
    };
  };
in
pythonSet.mkVirtualEnv "test-env" {
  pytest-agent = [ ];
  httpx = [ ];
}
