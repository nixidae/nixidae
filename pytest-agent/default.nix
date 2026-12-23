{
  # Where every dependency lives. nix/sources.nix says how it finds them.
  sources ? import ./nix/sources.nix,
  system ? builtins.currentSystem,
  pkgs ? import sources.nixpkgs {
    inherit system;
    config = { };
    overlays = [ (import ./nix/shared/nix-master.nix sources.nix-master) ];
  },
}:
let
  inherit ((import sources.nixvenv { inherit pkgs sources; }).lib) ps nixvenv;
  python = pkgs.python3;

  # The files `pyproject.toml` names, and not the whole source: a copy of
  # the source would change with `flake.lock`, which moves with every lock
  # commit.
  projectRoot = ps.projectSource {
    src = ./.;
    name = "pytest-agent-source";
  };

  # Adds `pytest-agent` to a pyproject set whose `projectRoots` holds
  # `projectRoot`.
  overlay = pySelf: _pyPrev: {
    pytest-agent = pySelf.callPackage (ps.mkProject {
      inherit projectRoot;
      inherit (pySelf) python;
      extra = rendered: {
        meta = rendered.meta // {
          platforms = pkgs.lib.platforms.unix;
        };
      };
    }) { };
  };

  setWith =
    extraRoots:
    ps.mkPythonSet {
      inherit python overlay;
      nixpkgsRoots =
        extraRoots
        ++ ps.nixpkgsRootsFor {
          inherit python;
          projectRoots = [ projectRoot ];
        };
    };
  pythonSet = setWith [ ];

  docsEnv =
    (setWith [
      python.pkgs.sphinx
      python.pkgs.myst-parser
      python.pkgs.furo
    ]).mkVirtualEnv
      "pytest-agent-docs-env"
      {
        pytest-agent = [ ];
        sphinx = [ ];
        myst-parser = [ ];
        furo = [ ];
      };

  # An installed `pytest-agent` and its `test` extra. The suite asks
  # `plugin_registered_via_entry_points()` whether to pass `-p
  # pytest_agent.plugin` to each inner pytest, and only installed
  # distribution metadata answers that right.
  testEnv = pythonSet.mkVirtualEnv "pytest-agent-test-env" {
    pytest-agent = [ "test" ];
  };
in
{
  packages = {
    inherit (pythonSet) pytest-agent;
    default = pkgs.lib.addMetaAttrs { mainProgram = "pytest-agent"; } (
      pythonSet.mkVirtualEnv "pytest-agent-env" { pytest-agent = [ ]; }
    );
  };
  # For a consumer's own pyproject set:
  #   mkPythonSet { ...; overlay = pytest-agent.lib.overlay; } with
  #   `pytest-agent.lib.projectRoot` among the roots it reads.
  lib = { inherit projectRoot overlay; };
  nixosModules = { };
  easykubenixModules = { };
  checks = pkgs.callPackages ./nix/checks.nix { inherit testEnv; };
  docs.default = pkgs.python3Packages.callPackage ./nix/docs.nix { inherit docsEnv; };
  shell = pkgs.mkShell {
    packages = [
      testEnv
      pkgs.ruff
      pkgs.zuban
    ];
  };
  ciTestWorkflows.tests = import ./ci/workflows/tests.nix;

  # Not public: the names may change without notice.
  internal = {
    inherit
      pkgs
      pythonSet
      testEnv
      nixvenv
      ;
  };
}
