{
  pkgs ? import <nixpkgs> { },
}:
let
  src = builtins.fetchTarball "https://github.com/nixidae/dinix/archive/main.tar.gz";
  dinix = import src {
    inherit pkgs;
    modules = [
      (
        { pkgs, lib, ... }:
        {
          system.services.redis = {
            imports = [ (lib.modules.importApply "${src}/services/redis.nix" { inherit (pkgs) redis; }) ];
            redis.bind = "0.0.0.0";
            # redis has no password here, and refuses other hosts without this.
            redis.extraConfig = "protected-mode no";
            # The container ends when redis ends.
            dinit.service.dinix.critical = true;
          };
        }
      )
    ];
  };
in
pkgs.dockerTools.buildLayeredImage {
  name = "my-redis";
  tag = "latest";
  config.Entrypoint = [ (pkgs.lib.getExe dinix.config.containerWrapper) ];
}
