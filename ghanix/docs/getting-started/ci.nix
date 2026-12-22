{
  pkgs ? import <nixpkgs> { },
}:
let
  ghalib =
    (import (builtins.fetchTarball "https://github.com/nixidae/ghanix/archive/main.tar.gz") {
      inherit (pkgs) lib;
    }).lib;
  workflow = ghalib.evalWorkflow {
    name = "Build";
    on.push = { };
    jobs.build = {
      runs-on = "ubuntu-latest";
      ghanix.checkout.enable = true;
      ghanix.nix.install.enable = true;
      steps = [ { run = "nix build --file ."; } ];
    };
  };
in
pkgs.runCommand "build.yml" {
  nativeBuildInputs = [ (pkgs.python3.withPackages (ps: [ ps.pyyaml ])) ];
  value = builtins.toJSON workflow;
  passAsFile = [ "value" ];
} ''python3 ${ghalib.toYamlScript} "$valuePath" > $out''
