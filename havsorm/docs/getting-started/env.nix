{
  pkgs ? import <nixpkgs> { },
}:
(import (builtins.fetchTarball "https://github.com/nixidae/havsorm/archive/main.tar.gz") {
  inherit pkgs;
}).packages.saltEnv
