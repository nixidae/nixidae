let
  pkgs = import <nixpkgs> { };
  pydd =
    (import (builtins.fetchTarball "https://github.com/nixidae/pydd/archive/main.tar.gz") { })
    .lib.recursive;
in
pydd.mkPlanner {
  name = "lines";
  plan = ./plan.py;
  menu = {
    sh = "${pkgs.bash}";
    text = builtins.path { path = ./text.txt; };
  };
}
