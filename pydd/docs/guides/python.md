# Python projects

This guide builds a program and a development shell from one uv project. The
last sections show Poetry, `pylock.toml` and single-file scripts.

[Getting started](../getting-started.md) has the Nix settings.

## The project

`uv lock` writes `uv.lock` beside this file:

```{literalinclude} python/pyproject.toml
:language: toml
```

Put this in `default.nix`:

```{literalinclude} python/default.nix
:language: nix
```

## Install the program

```console
$ nix build --file . app
$ ls result/bin
hello
$ ./result/bin/hello
61.9 GiB
```

- `application` puts only the programs of that member in `bin`. Without it,
  the result is the whole environment, with `bin/python`.
- `fromSdist` builds the member from its source distribution, as `uv build`
  does. **An application needs it.** A member is an editable install by
  default, which reads your checkout, and its program fails outside `shell`
  (nixidae/nixidae#2034).
- `groups = [ ]` leaves the `dev` group out. `uv sync` installs it, so pydd
  does too.

The result is an ordinary derivation. Put it in
`environment.systemPackages`, in `buildInputs`, or behind `wrapProgram` with
`overrideAttrs`. `override` changes the arguments:

```nix
app.override { python = pkgs.python313; }
```

## Work in a shell

```console
$ nix develop --file . shell
$ hello
$ pytest
```

The shell has every member as an editable install, with the `dev` group.
`PYDD_EDITABLE_ROOT` names your checkout, so an edit of the source needs no
build. The first `nix develop` after a change of the lock can fail with
`cannot operate on output 'out' of the unbuilt derivation`. Run it again
(nixidae/nixidae#2035).

## A stale lock

The planner compares `uv.lock` with `pyproject.toml`, and stops on a
difference:

```text
uv.lock is stale: 'hello' declares different dependencies than the lock file
resolved. pyproject.toml adds ['rich']. Run `uv lock` and build again.
```

An edit of a marker passes this check. `uvCheck = true` also asks uv.

## A build system that no lock names

A package without a wheel needs its build system, such as `hatchling`, and `uv.lock` does
not record it. pydd brings the common ones itself. For another one the build stops:

```text
the lock file does not hold the build system ['NAME']. uv.lock records no build system, so
a backend reaches it only as an ordinary package. Pin each one in a dependency group, with
`uv add --group build <name>`, and lock the project again.
```

```console
$ uv add --group build NAME
```

The command also writes `uv.lock`. The group stays out of the result, unless `groups` names
it.

## Choose what to install

| You want | Argument |
| --- | --- |
| one member of a workspace | `select = { my-lib = [ ]; }` |
| an extra | `extras = [ "docs" ]`, or `"all"` |
| a dependency group | `groups = [ "docs" ]`, or `"all"` |
| programs of two members | `application = [ "cli" "server" ]` |

[The reference](../reference/python.md) has every argument.

## Poetry

`pydd.python.poetry` reads `poetry.lock`, at lock version 2.1 or later:

```nix
pydd.python.poetry {
  project = ./.;
  mode = "wheel";
}
```

`poetry.lock` records no URL, so every package comes from PyPI. `mode` says
how to install the project itself, and `"editable"` is the default.

## `pylock.toml`

`pydd.python.pylock` reads the standard lock format of PEP 751:

```console
$ uv export --format pylock.toml --frozen -o pylock.toml
```

```nix
pydd.python.pylock { project = ./.; }
```

- Add `parse-toml-timestamps` to `experimental-features`: the format has
  dates.
- One file is one selection of extras and groups. Export one file for each.
- The format does not record what the project declared, so pydd cannot see a
  stale file.

## A script

`pydd.python.script` builds a file with a `# /// script` block. `uv lock
--script hello.py` writes `hello.py.lock` beside it:

```nix
pydd.python.script { script = ./hello.py; }
```

The result has the program `bin/hello`. The dependencies of a script come
from an index, not from git or a path.
