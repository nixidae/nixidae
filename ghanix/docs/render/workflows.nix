{
  pkgs ? import <nixpkgs> { },
}:
let
  inherit (pkgs) lib;
  ghalib =
    (import (builtins.fetchTarball "https://github.com/nixidae/ghanix/archive/main.tar.gz") {
      inherit lib;
    }).lib;

  # One attribute for each file of `.github/workflows/`.
  workflows = {
    build = ghalib.evalWorkflow {
      name = "Build";
      on.push = { };
      jobs.build = {
        runs-on = "ubuntu-latest";
        ghanix.checkout.enable = true;
        ghanix.nix.install.enable = true;
        steps = [ { run = "nix build --file ."; } ];
      };
    };
  };

  python = pkgs.python3.withPackages (ps: [ ps.pyyaml ]);
  rendered = pkgs.runCommand "workflows" { nativeBuildInputs = [ python ]; } (
    ''
      mkdir $out
    ''
    + lib.concatMapAttrsStringSep "\n" (
      name: workflow:
      "python3 ${ghalib.toYamlScript} ${builtins.toFile "${name}.json" (builtins.toJSON workflow)} > $out/${name}.yml"
    ) workflows
  );
in
{
  inherit rendered;

  # `nix run --file workflows.nix update` writes the files.
  update = pkgs.writeShellScriptBin "update" ''
    install -m 644 -Dt .github/workflows ${rendered}/*.yml
  '';

  # `nix build --file workflows.nix check` fails when a file is not what the
  # Nix code gives.
  check = pkgs.runCommand "workflows-check" { } ''
    for file in ${rendered}/*.yml; do
      diff -u ${./.github/workflows}/$(basename $file) $file
    done
    touch $out
  '';
}
