{
  # Where every dependency lives. nix/sources.nix says how it finds them.
  sources ? import ./nix/sources.nix,
  system ? builtins.currentSystem,
  pkgs ? import sources.nixpkgs {
    inherit system;
    config = { };
    overlays = [ (import ./nix/shared/nix-master.nix sources.nix-master) ];
  },
  # The Nix that modiff evaluates with: a huggorm lane, such as
  # `determinate`. null is huggorm's default lane.
  lane ? null,
}:
let
  # huggorm's set for the lane, so modiff links the Nix huggorm does.
  huggorm = import sources.huggorm { inherit pkgs sources system; };
  huggormLane = huggorm.lanes.${if lane == null then huggorm.lib.defaultLane else lane};
  inherit ((import sources.nixvenv { inherit pkgs sources; }).lib) ps;

  # What the wheel build reads, and nothing else.
  projectRoot = pkgs.lib.fileset.toSource {
    root = ./modiff;
    fileset = pkgs.lib.fileset.unions [
      ./modiff/pyproject.toml
      ./modiff/src
    ];
  };

  overlay = pySelf: _pyPrev: {
    modiff = pySelf.callPackage (ps.mkProject {
      inherit projectRoot;
      inherit (pySelf) python;
    }) { };
  };

  pythonSet = huggormLane.pythonSetWith {
    projectRoots = [ projectRoot ];
    inherit overlay;
  };

  # The tests read the working tree through `pythonpath` in pytest.ini.
  checkEnv = pythonSet.mkVirtualEnv "modiff-check-env" {
    modiff = [ "test" ];
  };

  # The dev shell installs modiff editable, from the checkout: an edit
  # under src/ is live with no rebuild. Its build reads only the metadata,
  # so the env does not change when the code does.
  editableRoot = pkgs.lib.fileset.toSource {
    root = ./modiff;
    fileset = pkgs.lib.fileset.unions [
      ./modiff/pyproject.toml
      ./modiff/src/modiff/__init__.py
    ];
  };
  editableSet = huggormLane.pythonSetWith {
    projectRoots = [ editableRoot ];
    overlay = pySelf: _pyPrev: {
      modiff = pySelf.callPackage (ps.mkEditableProject {
        projectRoot = editableRoot;
        root = toString ./modiff;
        inherit (pySelf) python;
      }) { };
    };
  };
  devEnv = editableSet.mkVirtualEnv "modiff-dev-env" {
    modiff = [ "test" ];
  };

  docsEnv =
    (huggormLane.pythonSetWith {
      projectRoots = [ projectRoot ];
      inherit overlay;
      nixpkgsRoots = with huggormLane.python3.pkgs; [
        sphinx
        myst-parser
        furo
      ];
    }).mkVirtualEnv
      "modiff-docs-env"
      {
        modiff = [ ];
        sphinx = [ ];
        myst-parser = [ ];
        furo = [ ];
      };
in
{
  packages = {
    inherit (pythonSet) modiff;
    # `nix run` reads `mainProgram`; without it, it runs `bin/modiff-env`.
    default = pkgs.lib.addMetaAttrs { mainProgram = "modiff"; } (
      pythonSet.mkVirtualEnv "modiff-env" { modiff = [ ]; }
    );
  };
  lib = { inherit projectRoot overlay; };
  ciTestWorkflows.tests = import ./ci/workflows/tests.nix;
  checks = pkgs.callPackages ./nix/checks.nix {
    devEnv = checkEnv;
    nixpkgsPath = pkgs.path;
  };
  docs.default = pkgs.python3Packages.callPackage ./nix/docs.nix { inherit docsEnv; };
  shell = pkgs.mkShell {
    packages = [
      devEnv
      pkgs.ruff
      pkgs.zuban
    ];
    # The tests and the default `--nixpkgs` read `<nixpkgs>`: the pinned one.
    NIX_PATH = "nixpkgs=${pkgs.path}";
  };
}
