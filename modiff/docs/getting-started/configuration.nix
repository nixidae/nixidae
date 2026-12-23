let
  pkgs = import <nixpkgs> { };
in
pkgs.lib.evalModules {
  specialArgs = { inherit pkgs; };
  modules = [
    (
      { lib, config, ... }:
      {
        options = {
          port = lib.mkOption {
            type = lib.types.port;
            default = 8080;
            description = "The port the service listens on.";
          };
          url = lib.mkOption { type = lib.types.str; };
          unit = lib.mkOption { type = lib.types.package; };
        };
        config = {
          url = "http://localhost:${toString config.port}/";
          unit = pkgs.writeText "hello.service" ''
            [Service]
            ExecStart=/bin/hello --url ${config.url}
          '';
        };
      }
    )
  ];
}
