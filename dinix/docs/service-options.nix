/**
  The options of each module in `services/`, by file name, for the reference
  page of the ported services.

  A service module goes in `system.services.<name>.imports`, and the options of
  dinix do not show what it adds there. Each one is evaluated alone, with a
  `dinit` option that only gives the state directory, for the defaults.
*/
{ pkgs }:
let
  inherit (pkgs) lib;
  inherit (import ../service-lib.nix) stateDir;

  optionsOf =
    file:
    let
      module = import file;
    in
    builtins.removeAttrs
      (lib.evalModules {
        class = "service";
        modules = [
          (lib.modules.importApply file (
            lib.mapAttrs (name: _: pkgs.${name} or { outPath = name; }) (lib.functionArgs module)
          ))
          {
            options.dinit.stateDir = lib.mkOption {
              type = lib.types.str;
              default = "${stateDir}/<name>";
            };
          }
          {
            # `process` and the other options of a service are the portable layer's.
            config._module = {
              check = false;
              args.name = "<name>";
            };
          }
        ];
      }).options
      [
        "_module"
        "dinit"
      ];
in
lib.mapAttrs' (
  file: _: lib.nameValuePair (lib.removeSuffix ".nix" file) (optionsOf (../services + "/${file}"))
) (builtins.readDir ../services)
