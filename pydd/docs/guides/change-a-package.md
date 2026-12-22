# Change one package

A lock file does not say how to compile a package. When a Python package
fails to build, or you need another version of its code, use the first row
that fits. Each one works in every mode.

| You need | Use |
| --- | --- |
| headers and libraries that nixpkgs gives the same package | nothing: pydd takes them from `python.pkgs` |
| another compiler, tool or library | `[tool.pydd.build-tools]`, or `buildTools` |
| a variable, a patch, a hook or a build setting | `[tool.pydd.overrides.<package>]`, or `overrides` |
| the package that nixpkgs builds | `[tool.pydd.from-nixpkgs]`, or `fromNixpkgs` |
| a build that none of these can express | `builders` |

The table in `pyproject.toml` and the argument do the same. The argument wins
for the package that it names. `poetry` and `pylock` read only the
`overrides` table, whose `build-tools` key names tools. `script` reads no
table, and takes the arguments.

The [Cargo](cargo.md) and [npm](npm.md) guides have their own ways.

## Compile a package

uv prefers a wheel. `no-binary-package` is uv's own setting to compile
instead:

```toml
[tool.uv]
no-binary-package = ["cffi"]

[tool.pydd.build-tools]
cffi = ["stdenv.cc", "pkg-config", "libffi.dev", "libffi"]
```

A name is an attribute of nixpkgs, and a dot walks into it. A list replaces
what pydd takes from nixpkgs for that package, so name everything the build
reads: the compiler, the headers (`libffi.dev`) and the library (`libffi`).

pydd adds each library that a built file needs to its RUNPATH.

## Set a variable, apply a patch

```toml
[tool.pydd.overrides.numpy]
config-settings = { setup-args = ["-Dblas=blas", "-Dlapack=lapack"] }
patches = ["patches/numpy.patch"]
env = { NPY_DISABLE_SVML = "1" }
post-install = "rm -r $out/bin"
```

A wheel is built already, so it takes `patches` and `post-install` only. Both
run in its `site-packages`. [Package overrides](../reference/overrides.md)
has each key.

## Take a package from nixpkgs

```toml
[tool.pydd.from-nixpkgs]
pyzmq = "python3Packages.pyzmq"
```

The package comes from nixpkgs' cache, with nixpkgs' libraries. The lock
still decides that it is in the environment. The version is that of nixpkgs,
and the planner prints both versions in its log.

## Change the dependencies of a package

```toml
[tool.pydd.overrides.rich]
dependencies = { add = ["typing-extensions"], drop = ["pygments"] }
```

An added package must be in `uv.lock`. Add it to a dependency group to put it
there.

## Build it yourself

`builders` takes a function for each package. It gets one artefact, and
returns a derivation:

```nix
pydd.python.uv {
  project = ./.;
  builders.psutil =
    { package, version, src, kind, ... }:
    if kind != "sdist" then
      null
    else
      pkgs.python3Packages.buildPythonPackage {
        pname = package;
        inherit version src;
        pyproject = true;
        build-system = [ pkgs.python3Packages.setuptools ];
      };
}
```

`null` keeps pydd's own build of that file.

## Read the log of a planner

When a plan fails, Nix ends with `failed to obtain derivation of …`. The
cause is higher in the log. `nix log` on the planner's `.drv` prints it
alone, with one line for each package that the planner chose:

```text
plan: humanize==4.17.0: humanize-4.17.0-py3-none-any.whl (wheel)
plan: psutil==7.2.2: psutil-7.2.2.tar.gz (sdist)
```
