# Package a pyproject.toml project

`lib.ps` builds a project from its `pyproject.toml`, with every dependency from
nixpkgs. The file already names the dependencies, so the Nix code does not
repeat them.

The example project has one module and one command:

```{literalinclude} project/pyproject.toml
:language: toml
```

Put this in `default.nix` beside it. It has three outputs, and this page and the
next two each use one:

```{literalinclude} project/default.nix
:language: nix
```

`ps` and `mkApp` need [pyproject.nix](https://pyproject-nix.github.io/pyproject.nix/),
which you pass as `sources.pyproject-nix`. Pin both archives to a commit in a
real project.

## What the code does

1. `nixpkgsRootsFor` reads the dependencies, the extras and the build system
   from `pyproject.toml`, and finds each one in `python.pkgs`.
2. `mkPythonSet` makes a package set of them and everything that they need.
3. `mkProject` builds your project, and the overlay adds it to the set.
4. `mkVirtualEnv` makes a venv from the set. Its argument names the packages
   and their extras: `{ hello = [ "test" ]; }`.

`projectSource` keeps the files that the build reads: `pyproject.toml`, the
packages that hatchling's `packages` key names, the readme and the licence. An
edit to a test then does not rebuild the package.

## Build it

```console
$ nix build --file . test
$ ./result/bin/python -c 'import hello; print(hello.__file__)'
/nix/store/...-hello-test/lib/python3.14/site-packages/hello/__init__.py
```

This venv holds the package as a user gets it. Run the test suite in it to
find a file that the package leaves out.

## When nixpkgs has no such package

The build stops with ``no nixpkgs Python package `NAME` ``. Add the package to
the overlay, and give its name to `nixpkgsRootsFor` as `exclude`:

```nix
nixpkgsRoots = ps.nixpkgsRootsFor {
  inherit python;
  projectRoots = [ ./. ];
  exclude = [ "other" ];
};
```

## Patch a package that nixpkgs has

Change the nixpkgs package, and put it in the overlay with `ps.liftNixpkgsPackage`:

```nix
overlay = final: _prev: {
  hello = final.callPackage build { };
  idna = ps.liftNixpkgsPackage python (
    python.pkgs.idna.overridePythonAttrs (old: {
      patches = (old.patches or [ ]) ++ [ ./idna.patch ];
    })
  );
};
```

`overrideAttrs` on the package in the set does not work: that package is only a copy of
what nixpkgs built, so the patch reaches no build.
