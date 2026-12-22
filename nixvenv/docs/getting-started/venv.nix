{
  pkgs ? import <nixpkgs> { },
}:
let
  inherit
    ((import (builtins.fetchTarball "https://github.com/nixidae/nixvenv/archive/main.tar.gz") {
      inherit pkgs;
    }).lib
    )
    nixvenv
    ;
in
nixvenv {
  python = pkgs.python3;
  packages = ps: [ ps.httpx ];
}
