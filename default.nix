let
  compat = import ./nix/compat.nix;
in
{
  inputs ? compat,
  system ? builtins.currentSystem,
  pkgs ? import inputs.nixpkgs {
    inherit system;
    # nixkube asks for this, and so does pynix. One package set for
    # everybody means the root has to ask for it too, or those two would each
    # need a set of their own and the sharing would be gone.
    config.allowUnfree = true;
    overlays = [ (import ./nix/shared/nix-master.nix inputs.nix-master) ];
  },
}:
rec {
  # Every source, as a directory. Each one takes this and imports what it
  # wants. nix/wire.nix is the one implementation, and a source's own
  # nix/sources.nix calls it too.
  sources = import ./nix/wire.nix { inherit inputs; };

  # Read a flake we do not own, with these sources in place of its own lock.
  callFlake = import ./nix/call-flake.nix { inherit sources; };

  shell = pkgs.callPackage ./pkgs/shell { };

  # Write each source's flake.lock, and export each source to its own
  # repository. .github/workflows/josh-export.yml runs both.
  lock-subtrees = pkgs.callPackage ./pkgs/lock-subtrees { };
  josh-export = pkgs.callPackage ./pkgs/josh-export { };
  # The josh josh-export runs, for a job that needs a source's own commit.
  inherit (pkgs) josh;
  # The ruff pyedit.toml fixes staged Python with.
  inherit (pkgs) ruff;

  # -- the sources -----------------------------------------------------------
  #
  # Each one is also a repository somebody can build on its own, exported by
  # josh. A source called here gets the arguments its own default.nix would
  # give itself, so the two builds are the same derivations.
  pynixd = import sources.pynixd { inherit pkgs sources; };

  pynix = import sources.pynix { inherit pkgs sources system; };

  easykubenix = import sources.easykubenix { inherit pkgs sources system; };

  # The kr8s apply engine easykubenix's `ekn` builds on.
  kappy = import sources.kappy { inherit pkgs sources system; };

  nixkube = import sources.nixkube { inherit pkgs sources system; };

  # What a nixpkgs change rebuilds, for a review bot. A part of pynix, kept
  # here by name for its users (croshome) and for the docs site.
  inherit (pynix) pynix-review;

  # A module configuration edited live: the options an edit changes, and
  # the derivations it rebuilds. On huggorm's set.
  modiff = import sources.modiff { inherit pkgs sources system; };

  # The pytest plugin for runs an agent drives. No Nix and no nixidae
  # dependency of its own.
  pytest-agent = import sources.pytest-agent { inherit pkgs sources system; };

  # NixOS integration tests on User-Mode Linux, so a guest is a process and a
  # test is a derivation that passes or fails.
  vivarium = import sources.vivarium { inherit pkgs sources; };

  # huggorm and the two built on it take a package set of their own, with no
  # config: their flakes build the same one, and a plain `import nixpkgs { }`
  # would read ~/.config/nixpkgs.
  huggormPkgs = import inputs.nixpkgs {
    inherit system;
    config = { };
    overlays = [ (import ./nix/shared/nix-master.nix inputs.nix-master) ];
  };
  huggorm = import sources.huggorm {
    inherit sources;
    pkgs = huggormPkgs;
  };

  pydd = import sources.pydd {
    inherit sources;
    pkgs = huggormPkgs;
    huggormSet = huggorm;
  };

  havsorm = import sources.havsorm {
    inherit sources huggorm;
    pkgs = huggormPkgs;
  };

  # Every output that links huggorm, once for each lane: huggorm's lanes, plus
  # `stable` and `latest`, which pynix names. `lanes.determinate.ekn` is
  # the `ekn` that evaluates with Determinate Nix. nixidae/nixidae#1108.
  #
  # Not here: pydd picks its lanes for their features, pynixd ships no
  # huggorm, and kappy's closure holds none.
  lanes = pkgs.lib.mapAttrs (name: lane: {
    inherit (lane) pynix pynix-lsp;
    inherit (easykubenix.internal.lanes.${name}) ekn;
    inherit
      ((import sources.havsorm {
        inherit sources huggorm;
        pkgs = huggormPkgs;
        huggormPackage = lane.huggorm;
      }).packages
      )
      havsorm
      ;
    # `stable` and `latest` are pynix's names; huggorm has the lane itself.
    inherit
      ((import sources.vivarium {
        inherit pkgs sources system;
        lane = huggorm.lib.aliases.${name} or name;
      }).packages
      )
      vivarium
      ;
    pynix-review =
      (import (sources.pynix + "/pynix-review") {
        inherit pkgs sources system;
        lane = huggorm.lib.aliases.${name} or name;
      }).packages.default;
  }) pynix.lanes;

  ghanix = import sources.ghanix { inherit pkgs sources; };

  nixvenv = import sources.nixvenv { inherit pkgs; };

  # dinit services from Nix modules. `default.nix` is the library a consumer
  # calls with its own modules; this is `dev.nix`, the tests, tools and docs.
  dinix = import "${sources.dinix}/dev.nix" { inherit pkgs sources; };

  # The test workflows of every source, rendered for this repository.
  # nix/ci.nix says how.
  ci = import ./nix/ci.nix {
    inherit (pkgs) lib;
    inherit pkgs ghanix;
    inherit (nixvenv.lib) nixvenv;
    remoteBuilder = ghanix.lib.steps.remoteBuilder (import ./nix/remote-builder.nix);
    cachix = ghanix.lib.steps.cachix { skipPush = true; };
    sets = {
      inherit
        dinix
        easykubenix
        havsorm
        huggorm
        kappy
        modiff
        nixkube
        nixvenv
        pydd
        pynix
        pynixd
        pytest-agent
        vivarium
        ;
    };
  };
  ci-workflow-update = ci.update;

  # What `.github/workflows/cache.yml` pushes to nixidae.cachix.org: the
  # packages of each project, in one derivation, so a push takes their runtime
  # closures and nothing that only a build read. nixkube's CI pushes its own,
  # to nixkube.cachix.org.
  published =
    pkgs.lib.mapAttrs
      (
        name: set:
        pkgs.linkFarm "${name}-packages" (
          pkgs.lib.filterAttrs (_: pkgs.lib.isDerivation) (removeAttrs set.packages [ "default" ])
        )
      )
      {
        inherit
          easykubenix
          havsorm
          huggorm
          kappy
          modiff
          pydd
          pynix
          pynixd
          pytest-agent
          vivarium
          ;
      };
  # The workflows that run once a day: `pins` runs each of them on the moved
  # pins before it lands them.
  ciDailyWorkflows = map (name: "${name}.yml") (
    builtins.attrNames (pkgs.lib.filterAttrs (_: workflow: workflow.on ? schedule) ci.workflows)
  );
  pins = pkgs.callPackage ./pkgs/pins { inherit lock-subtrees; };
  # `ci run` and `ci sweep`; `ci` is the workflow set above.
  ci-cli = pkgs.callPackage ./pkgs/ci { };

  # The files every source shares. nix/shared-config.nix.
  sharedConfig = import ./nix/shared-config.nix {
    inherit (pkgs) lib;
    inherit pkgs;
    sources = [
      "dinix"
      "easykubenix"
      "havsorm"
      "huggorm"
      "kappy"
      "modiff"
      "nixkube"
      "nixvenv"
      "pydd"
      "pynix"
      "pynixd"
      "pytest-agent"
      "vivarium"
    ];
    wired = [
      "dinix"
      "easykubenix"
      "havsorm"
      "huggorm"
      "kappy"
      "modiff"
      "nixkube"
      "pydd"
      "pynix"
      "pynixd"
      "pytest-agent"
      "vivarium"
    ];
    documented = [
      "dinix"
      "easykubenix"
      "ghanix"
      "havsorm"
      "huggorm"
      "kappy"
      "modiff"
      "nixkube"
      "nixvenv"
      "pydd"
      "pynix"
      "pynixd"
      "pytest-agent"
      "vivarium"
    ];
  };
  shared-config-update = sharedConfig.update;

  # The nixidae site, nixidae.org: a landing page from nix/projects.nix, and
  # each project's docs site under `<name>/`. A project without
  # `docs.default` is left out.
  docs.default =
    let
      inherit (pkgs) lib;
      sets = {
        inherit
          dinix
          easykubenix
          ghanix
          havsorm
          huggorm
          kappy
          modiff
          nixkube
          nixvenv
          pydd
          pynix
          pynix-review
          pynixd
          pytest-agent
          vivarium
          ;
      };
      groups = map (
        group: group // { projects = builtins.filter (p: sets.${p.name}.docs ? default) group.projects; }
      ) (import ./nix/projects.nix).groups;
    in
    pkgs.python3Packages.callPackage ./nix/site.nix {
      inherit (nixvenv.lib) nixvenv;
      inherit groups;
      sites = lib.listToAttrs (
        map (p: lib.nameValuePair p.name sets.${p.name}.docs.default) (
          lib.concatMap (group: group.projects) groups
        )
      );
    };

  # The one Nix formatter. nix/nixfmt.nix.
  nixFormat = import ./nix/nixfmt.nix {
    inherit (pkgs) lib;
    inherit pkgs;
  };
  nixfmt-update = nixFormat.update;

  # The one Nix linter. nix/statix.nix.
  nixLint = import ./nix/statix.nix {
    inherit (pkgs) lib;
    inherit pkgs;
  };
  statix-fix = nixLint.fix;

  checks = {
    # That every tracked .nix file is formatted.
    nixfmt = nixFormat.check;

    # That statix finds nothing in any tracked .nix file.
    statix = nixLint.check;

    # That every committed `<source>-*.yml` is what its source renders.
    ciWorkflows = ci.check;

    # That every CI action reference is pinned to a commit SHA.
    ciPins = pkgs.callPackage ./nix/ci-pins.nix { inherit sources; };
    # pkgs/pins/test_actions.py: which release a CI action moves to.
    pins = pins.test;

    # That every source's copy of nix/shared/ is the same bytes.
    sharedConfig = sharedConfig.check;

    # That calling a flake we do not own uses our inputs and not its lock.
    # nix/examples/call-flake.nix is the worked example as well as the gate.
    callFlake = pkgs.callPackage ./nix/examples/call-flake.nix {
      inherit sources pkgs callFlake;
    };

    # That the example of every getting-started page evaluates, and runs where
    # it needs no cluster and no guest.
    docExamples = pkgs.callPackage ./nix/doc-examples.nix { inherit sources; };

    # That the graphs and the architecture pages name code that exists.
    docGraphs = pkgs.callPackage ./nix/doc-graphs.nix { inherit sources; };

    licenses = pkgs.callPackage ./nix/licenses.nix { inherit sources; };

    pythonpath = pkgs.callPackage ./nix/pythonpath.nix { inherit sources; };

    mypyIni = pkgs.callPackage ./nix/mypy-ini.nix { inherit sources; };

    # That a ghanix job with every option that adds a step has a cap on each one.
    ghanixDeriveTimeout = ghanix.checks.deriveTimeout;
  };
}
