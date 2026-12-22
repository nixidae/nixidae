{
  pkgs ? import <nixpkgs> { },
}:
let
  huggorm = import (builtins.fetchTarball "https://github.com/nixidae/huggorm/archive/main.tar.gz") {
    inherit pkgs;
  };
in
pkgs.python3.withPackages (_: [ huggorm.packages.huggorm ])
