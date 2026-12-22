{ pkgs, ... }:
let
  havsorm = import (builtins.fetchTarball "https://github.com/nixidae/havsorm/archive/main.tar.gz") {
    inherit pkgs;
  };
in
{
  imports = [ havsorm.nixosModules.default ];
  services.havsorm.package = havsorm.packages.saltEnv;
  services.salt.minion = {
    enable = true;
    configuration.master = "salt.example.com";
  };
}
