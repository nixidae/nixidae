# Four small builds for the recording. Each run builds them again.
{
  pkgs ? import <nixpkgs> { },
}:
let
  step =
    name: seconds: inputs:
    pkgs.runCommand name {
      inherit inputs;
      now = builtins.currentTime;
    } "sleep ${toString seconds}; echo ${name} > $out";
  parser = step "parser" 3 [ ];
  assets = step "assets" 5 [ ];
  server = step "server" 3 [ parser ];
in
{
  site = step "site" 2 [
    server
    assets
  ];
}
