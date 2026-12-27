# ghanix -- render GitHub Actions workflows from a NixOS-module-system
# schema, evaluated down to plain YAML-able values.
#
# It needs `lib` and nothing else: nixpkgs' `lib`, for `lib.evalModules`,
# `lib.types` and `lib.asserts`. No flake, no store path, no nixpkgs source,
# no project plumbing. That is why it is a repository rather than a
# directory, and it is the property to keep.
#
# Usage:
#   ghalib = (import sources.ghanix { inherit lib; }).lib;
#   ghalib.evalWorkflow {
#     name = "On commit";
#     on = { push = { }; };
#     jobs.build.steps = [ (ghalib.steps.checkout { }) ];
#   }
#
# `evalWorkflow` returns an attrset, not text. Writing the file is still the
# caller's job, because the callers disagree about the gate and about the
# formatter. They agree about the writer, so `toYamlScript` is here.
#
# YAML is a superset of JSON, so `builtins.toJSON` into a `.yml` file also
# works and needs no builder at all. It is unreadable in a diff.
#
# Input and output follow the schema of nixidae/nixidae#1103, with the
# functions under `lib`. `{ lib }` alone also works, for a caller with no
# nixpkgs: `lib` reads only `pkgs.lib`. Only `docs` reads `pkgs` and
# `sources`, and it is empty without them.
{
  pkgs ? null,
  lib ? pkgs.lib,
  sources ? null,
  ...
}:
let
  schema = import ./schema.nix { inherit lib; };
  steps = import ./steps.nix { inherit lib; };
  ghalib =
    schema
    // steps
    // import ./matrix.nix { inherit lib; }
    // {
      /**
        Path of a Python script that takes a JSON file and prints YAML. It needs
        PyYAML.

        A string of more than one line becomes a literal block, the key `on` is
        quoted, and no line is wrapped. A step that is in several jobs is written
        once, with a YAML anchor: GitHub refuses a workflow over 512,000 bytes. It
        is a path and not a derivation, because ghanix has no nixpkgs to build one
        with.

        # Example

        ```nix
        pkgs.runCommand "ci.yml" {
          nativeBuildInputs = [ (pkgs.python3.withPackages (ps: [ ps.pyyaml ])) ];
          value = builtins.toJSON workflow;
          passAsFile = [ "value" ];
        } ''python3 ${lib.toYamlScript} "$valuePath" > $out''
        ```
      */
      toYamlScript = ./to_yaml.py;
    };
in
{
  packages = { };
  lib = ghalib;
  nixosModules = { };
  easykubenixModules = { };
  checks = lib.optionalAttrs (pkgs != null) {
    # `deriveTimeout` throws on a step with no cap, and a caller cannot cap a
    # step that a job option adds. So every option that adds a step is on here.
    deriveTimeout =
      let
        job = install: {
          ghanix = {
            deriveTimeout.enable = true;
            checkout.enable = true;
            freeDiskSpace.enable = true;
            nix.install = {
              enable = true;
            }
            // install;
            nix.cachix.enable = true;
            remoteBuilder = {
              enable = true;
              uri = "ssh-ng://builder@example.org";
              hostKey = "ssh-ed25519 AAAA";
              secret = "BUILDER_KEY";
            };
            userNamespaces.enable = true;
            openKvm.enable = true;
            limits.enable = true;
          };
        };
        workflow = ghalib.evalWorkflow {
          on.push = { };
          jobs = {
            nix = job { };
            pynixd = job {
              daemon = "pynixd";
              pynixdArtifact = "pynixd";
              pynixdGhaCache = true;
            };
          };
        };
      in
      pkgs.writeText "ghanix-derive-timeout.json" (builtins.toJSON workflow);
  };
  docs = lib.optionalAttrs (pkgs != null && sources != null) {
    default = pkgs.python3Packages.callPackage ./nix/docs.nix {
      inherit ((import sources.nixvenv { inherit pkgs; }).lib) nixvenv;
      # ghanix takes `lib` alone, so the expression imports it with that.
      optionsJson = import ./nix/shared/options-json.nix { inherit pkgs sources; } {
        source = "ghanix";
        options = "(lib.evalModules { modules = (import sources.ghanix { inherit lib; }).lib.workflowModules; }).options";
      };
    };
  };
  ciTestWorkflows = { };
}
