# Python functions

Each function is under `pydd.python`, where `pydd` is one of the modes of
`lib`. Each returns an ordinary derivation, with `override` over these
arguments and with `overrideAttrs`.

The attributes beside the result:

| Attribute | Holds |
| --- | --- |
| `env` | the environment, also when the result is an application |
| `planner` | the planner's derivation |
| `dynamic` | the output that the planner submits, as a string |
| `closure` | what the planner runs on, to copy to a store |
| `app`, `shell`, `lockCheck` | `uv` only: the application, a development shell, and uv's own check of the lock |

## `pydd.python.uv`

An environment from `pyproject.toml` and `uv.lock`.

```{nix-arguments} ../../lib/python/uv.nix
:skip: pkgs pydd
```

(tool-pydd)=
### `[tool.pydd]` in `pyproject.toml`

Only `uv` reads all of these. `poetry` and `pylock` read `overrides`.

| Key | Value |
| --- | --- |
| `build-tools` | a table of package to a list of nixpkgs attributes; as `buildTools` |
| `from-nixpkgs` | a table of package to one nixpkgs attribute; as `fromNixpkgs` |
| `from-sdist` | a list of members; as `fromSdist` |
| `overrides.<package>` | [package overrides](overrides.md) |

pydd also reads `no-binary-package`, `default-groups`,
`workspace.members` and `workspace.exclude` of `[tool.uv]`.

## `pydd.python.poetry`

An environment from `pyproject.toml` and `poetry.lock`.

```{nix-arguments} ../../lib/python/poetry.nix
:skip: pkgs pydd
```

## `pydd.python.pylock`

An environment from a PEP 751 lock file.

```{nix-arguments} ../../lib/python/pylock.nix
:skip: pkgs pydd
```

## `pydd.python.script`

A PEP 723 script, with its environment.

```{nix-arguments} ../../lib/python/script.nix
:skip: pkgs pydd
```
