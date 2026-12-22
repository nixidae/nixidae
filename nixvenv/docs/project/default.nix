{
  pkgs ? import <nixpkgs> { },
}:
let
  fetch = repo: builtins.fetchTarball "https://github.com/${repo}/archive/HEAD.tar.gz";
  nixvenv = import (fetch "nixidae/nixvenv") {
    inherit pkgs;
    sources.pyproject-nix = fetch "pyproject-nix/pyproject.nix";
  };
  inherit (nixvenv.lib) ps mkApp;
  python = pkgs.python3;

  # A set with this project in it, built by `build`.
  setWith =
    build:
    ps.mkPythonSet {
      inherit python;
      nixpkgsRoots = ps.nixpkgsRootsFor {
        inherit python;
        projectRoots = [ ./. ];
      };
      overlay = final: _prev: { hello = final.callPackage build { }; };
    };

  pythonSet = setWith (
    ps.mkProject {
      inherit python;
      projectRoot = ps.projectSource {
        src = ./.;
        name = "hello";
      };
    }
  );

  editableSet = setWith (
    ps.mkEditableProject {
      inherit python;
      projectRoot = ./.;
      root = toString ./.;
    }
  );
in
{
  # The program alone: `bin/hello`.
  app = mkApp {
    name = "hello";
    inherit pythonSet;
  };

  # A venv with the package and its test tools, as a user gets them.
  test = pythonSet.mkVirtualEnv "hello-test" { hello = [ "test" ]; };

  # The same, and an edit in `src/` reaches the next import with no build.
  dev = editableSet.mkVirtualEnv "hello-dev" { hello = [ "test" ]; };
}
