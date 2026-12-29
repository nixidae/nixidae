/**
  Determinate Nix, built against this nixpkgs: the component scope the
  fork's flake gives as `lib.makeComponents { pkgs }`, without evaluating
  the flake. Of its inputs, `bdwgc` and nixpkgs' boost reach a build, at the
  revisions its `flake.lock` names.

  nixpkgs' `nixComponents_*` builder cannot take this tree: it vendors its
  own `packaging/components.nix`, and the fork's takes other arguments and
  its own collector.

  Native only: no splicing, so no cross build.
*/
{ pkgs, sources }:
let
  inherit (pkgs) lib;
  src = sources.nix-determinate;
  # The fork's own pins, so they move with it. Its nixpkgs is a flakehub.com
  # tarball; GitHub gives the same tree under the same hash.
  locked = name: (lib.importJSON "${src}/flake.lock").nodes.${name}.locked;
  forkNixpkgs = builtins.fetchTree {
    type = "github";
    owner = "NixOS";
    repo = "nixpkgs";
    inherit (locked "nixpkgs") rev narHash;
  };
  # `dependencies.nix` names one `boostNNN`, and nixpkgs drops old ones. Each
  # is the fork's nixpkgs' recipe and source, built with this nixpkgs' compiler.
  boosts = lib.filterAttrs (name: _: lib.hasPrefix "boost" name) (
    pkgs.callPackage "${forkNixpkgs}/pkgs/development/libraries/boost" { }
  );
  dependencies =
    (lib.makeScope pkgs.newScope (
      import "${src}/packaging/dependencies.nix" {
        inputs.bdwgc = builtins.fetchTree (locked "bdwgc");
        pkgs = pkgs // boosts;
        inherit (pkgs) stdenv;
      }
    )).overrideScope
      (
        _: prev: {
          # cargo 1.100 writes a build script's output to
          # `build/<package>/<hash>`, older ones to `build/<package>-<hash>`.
          # stdenv sets `nullglob`, so only the layout that exists is copied.
          wasmtime = prev.wasmtime.overrideAttrs (old: {
            postInstall =
              let
                glob =
                  dir: "target/${pkgs.stdenv.hostPlatform.rust.cargoShortTarget}/release/build/${dir}/out/include";
                hashed = glob "wasmtime-c-api-impl-*";
              in
              lib.replaceStrings [ hashed ] [ "${hashed} ${glob "wasmtime-c-api-impl/*"}" ] old.postInstall;
          });
        }
      );
in
{
  # Not meson's default build directory, `build`. With unity on, meson
  # 1.12 reads `src/libstore/build/build-log.cc` as a file in that
  # directory and includes `build/build/build-log.cc`. The fork pins
  # nixpkgs 26.05, whose meson 1.10 does not.
  components =
    (lib.makeScope dependencies.newScope (
      import "${src}/packaging/components.nix" {
        inherit lib pkgs src;
        officialRelease = true;
        maintainers = [ ];
      }
    )).overrideAllMesonComponents
      (_: _: { mesonBuildDir = "_build"; });
  # Every component states the fork's version (`.version-determinate`).
  # `.version` holds the NixOS/nix release it builds on.
  upstreamVersion = lib.fileContents "${src}/.version";
  # The fork's bdwgc, with the fork's configuration, and the boost its
  # components link.
  inherit (dependencies) boehmgc boost;
}
