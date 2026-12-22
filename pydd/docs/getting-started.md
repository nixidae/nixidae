# Getting started

This page builds the environment of a uv project. The planner reads
`uv.lock` while Nix builds, and writes one derivation for each package.

(choose-a-mode)=
## Choose a mode

A mode is the way a planner gives its derivations to Nix. Each mode is an
attribute of `lib`, and brings its own Nix, huggorm and Python.

| Your Nix | Use | It builds |
| --- | --- | --- |
| a release, and you can change `nix.conf` of the builder | `lib.recursive` | Python, Cargo, npm |
| a release, with no system feature on the builder | `lib.out` | Python, and npm from `package-lock.json` |
| Nix master, with `builder-rpc-v0` | `lib.cli` | Python, Cargo, npm |

**Start with `lib.recursive`.** Every page of this site uses it. To use
another mode, change that one name: each mode gives the same environment.
[Modes](modes.md) compares them, with measurements.

## Configure Nix

Put this in `nix.conf` of the machine that builds, and restart the daemon:

```ini
extra-experimental-features = nix-command ca-derivations dynamic-derivations recursive-nix
extra-system-features = recursive-nix
```

`lib.out` does not need `recursive-nix`. `lib.cli` needs the system feature
`builder-rpc-v0` in its place. A machine that only downloads the result needs
the first three features, and no system feature.

## Build an environment

Put this in `env.nix`, beside `pyproject.toml` and `uv.lock`:

```{literalinclude} getting-started/env.nix
:language: nix
```

```console
$ nix build --file env.nix
$ ./result/bin/python -c 'import requests'
```

The build downloads only the files that the planner chooses for this
platform.

## Next

- [Python projects](guides/python.md): a program, a development shell, and
  Poetry, `pylock.toml` and scripts.
- [Change one package](guides/change-a-package.md): a compiler, a patch, or a
  package from nixpkgs.
- [Cargo projects](guides/cargo.md) and [npm projects](guides/npm.md).
- [Write a planner](guides/planner.md).
