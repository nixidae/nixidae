# The pins, and a wrapper. `default.nix` is the whole definition; every
# output here is an attribute of it.
#
# Every input is `flake = false`. The sources import what they want as
# directories, so no input resolves a lock of its own, and `flake.lock` stays
# flat: `nix/compat.nix` reads it for `default.nix` with one `fetchTree` per
# node, so the flake and a build from the file read one lock.
#
# `nix flake update <name>` moves a pin.
{
  inputs = {
    nixpkgs = {
      url = "github:NixOS/nixpkgs/nixpkgs-unstable";
      flake = false;
    };
    # The latest NixOS release. huggorm builds against it too, so a Nix user
    # on a release gets lanes that were tested there (nixidae/nixidae#659).
    nixpkgs-release = {
      url = "github:NixOS/nixpkgs/nixos-26.05";
      flake = false;
    };
    flake-compatish = {
      url = "github:lillecarl/flake-compatish";
      flake = false;
    };
    # Forks for upstream: every patch there has to be one upstream could take.
    # An ignored checkout at ./kr8s, ./containerd, ./anyio, ./argcomplete or ./cel-python takes the place of the pin.
    # argcomplete: one branch per fix on upstream main, joined by the `octopus` merge.
    argcomplete = {
      url = "github:Lillecarl/argcomplete/octopus";
      flake = false;
    };
    anyio = {
      url = "github:Lillecarl/anyio/fixes-4.14.2";
      flake = false;
    };
    # kr8s: one branch per fix on upstream main; `octopus-good` is a snapshot of the `octopus` merge.
    kr8s = {
      url = "github:nixidae/kr8s/octopus-good";
      flake = false;
    };
    # cel-python: laid out as kr8s. ekn evaluates CRD rules and admission policies with it.
    cel-python = {
      url = "github:nixidae/cel-python/octopus-good";
      flake = false;
    };
    containerd = {
      url = "github:Lillecarl/containerd";
      flake = false;
    };
    deferimport = {
      url = "github:Lillecarl/deferimport";
      flake = false;
    };
    # Upstream plus two license fixes (PEP 639 strings, nixpkgsPrebuilt's meta),
    # until upstream merges them.
    pyproject-nix = {
      url = "github:Lillecarl/pyproject.nix/fixes-licenses";
      flake = false;
    };
    tree-sitter-nix-numtide = {
      url = "github:numtide/tree-sitter-nix";
      flake = false;
    };
    adios = {
      url = "github:adisbladis/adios";
      flake = false;
    };
    treefmt-nix = {
      url = "github:numtide/treefmt-nix";
      flake = false;
    };
    nix2container = {
      url = "github:nlewo/nix2container";
      flake = false;
    };
    opentofu-registry = {
      url = "github:opentofu/registry";
      flake = false;
    };
    # Determinate Nix, and the collector its flake pins. huggorm builds a lane
    # on it (nixidae/nixidae#1054). Move both together: the fork's flake.lock
    # names the bdwgc revision.
    nix-determinate = {
      url = "github:DeterminateSystems/nix-src/v3.25.0";
      flake = false;
    };
    bdwgc-determinate = {
      url = "github:DeterminateSystems/bdwgc/021d8526504250669958da921b6744da60bdf6b1";
      flake = false;
    };
    # Nix master, for every `nixVersions.git` here (huggorm/nix/nix-master.nix).
    # nixpkgs' own master pin lags by weeks; the daily pin bump moves this one.
    nix-master = {
      url = "github:NixOS/nix/master";
      flake = false;
    };
  };

  outputs =
    inputs:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      perSystem = builtins.listToAttrs (
        map (system: {
          name = system;
          value = import ./default.nix { inherit inputs system; };
        }) systems
      );
    in
    {
      legacyPackages = perSystem;
      devShells = builtins.mapAttrs (_: p: { default = p.shell; }) perSystem;
    };
}
