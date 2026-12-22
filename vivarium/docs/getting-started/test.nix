let
  inherit
    ((import (builtins.fetchTarball "https://github.com/nixidae/vivarium/archive/main.tar.gz") { }).lib)
    mkTest
    ;
in
mkTest {
  name = "hello";
  nodes.machine =
    { pkgs, ... }:
    {
      environment.systemPackages = [ pkgs.hello ];
    };
  phases.check = {
    script = ./check.py;
    after = [ "boot" ];
  };
}
