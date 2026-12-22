{ pkgs, ... }:
let
  pynix = import (builtins.fetchTarball "https://github.com/nixidae/pynix/archive/main.tar.gz") {
    inherit pkgs;
  };
in
{
  environment.systemPackages = [ pynix.packages.pynix ];
}
