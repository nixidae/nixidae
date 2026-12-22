{
  pkgs ? import <nixpkgs> { },
}:
let
  fetch = repo: builtins.fetchTarball "https://github.com/nixidae/${repo}/archive/main.tar.gz";
  pynix = import (fetch "pynix") { inherit pkgs; };
  kappy = (import (fetch "kappy") { inherit pkgs; }).lib;
  pythonSet = pynix.lib.pythonSetWith {
    projectRoots = [ kappy.projectRoot ];
    inherit (kappy) overlay;
  };
in
pythonSet.mkVirtualEnv "kappy-env" { kappy = [ ]; }
