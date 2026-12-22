# The uv projects that pydd's tests build

uv wrote the `uv.lock` of each project here. `default.nix` names each check
and its arguments. A check builds the environment of one project, and runs
what it holds.

```console
$ nix run --file . internal.test-projects
$ nix run --file . internal.test-projects -- pure-app git-app
$ nix run --file . internal.run -- projects.cli.pure-app
```

Run them from `pydd/`. The first command builds every check in nine modes, and
compares the environments. Each one builds in a private store, so the Nix of
your machine does not matter.

## The projects

| project | what it covers |
| --- | --- |
| `pure-app` | a virtual root, and wheels that are all pure Python |
| `packaged-app` | a project that hatchling builds, and `mdurl` from its sdist |
| `workspace` | one lock, a virtual root and two members |
| `binary-app` | a wheel with compiled code, `pyzmq`, from the index and from nixpkgs |
| `git-app` | a dependency in a subdirectory of a git repository |
| `vendored-app` | a wheel and an sdist that the project names by path |
| `local-index` | a registry that is a directory of the project |
| `native-app` | two sdists that need a compiler, `psutil` and `cffi` |
| `numpy-sdist`, `zmq-sdist` | sdists that link libraries of nixpkgs |
| `script-app` | a PEP 723 script, also with changed dependencies |
| `wheel-features` | the corners of the wheel format |
| `abi-probe`, `platform-probe`, `hook-probe` | which wheel a target takes, and what a backend asks for |

## Change a project

**The build refuses a lock that a project has grown past.** So run `uv lock`
in the directory of the project after each edit of its `pyproject.toml`.
[Facts](../../docs/facts.md) says what the comparison covers.

Use the uv of the pinned nixpkgs, and an interpreter of nixpkgs. uv downloads
a CPython for a generic Linux by default, and NixOS refuses to start it:

```console
$ py=$(nix build --file . internal.pkgs.python313 --no-link --print-out-paths)
$ export UV_PYTHON_DOWNLOADS=never UV_PYTHON="$py/bin/python3.13"
$ nix run --file . internal.pkgs.uv -- lock --project tests/projects/pure-app
```

`pure-app` and `workspace` also hold a `pylock.toml`. It records no
declaration, so nothing refuses a stale one. Export it again after each
`uv lock`:

```console
$ uv export --format pylock.toml --frozen --all-packages -o pylock.toml
```

Lock `script-app` with `uv lock --script hello.py`.

**`.python-version` says 3.13, and the checks plan for 3.14**, the
`pkgs.python3` of the pinned nixpkgs. The lock says `requires-python =
">=3.13"`, and 3.14 satisfies it.

## The `build` group

Several projects hold their build backend and `installer` in a dependency
group `build`. No lock records a build backend, so a group is how a project
pins one. The checks do not select the group, so its packages stay out of the
environment.

A project does not need the group for a common backend. pydd's own lock
(`lib/python/build-systems`) has the installer and the backends that a
project's lock lacks. The project's lock wins.

## Notes on single projects

### `packaged-app`

`check-packaged.nix` installs the project as an editable, as `uv sync` does.
`check-sdist.nix` installs it from its own source distribution, which `uv
build` writes and an index serves. That takes two nodes:

| node | hook | output |
| --- | --- | --- |
| `packaged-app-sdist` | `build_sdist` over the tree | `packaged_app-0.1.0.tar.gz` |
| `packaged-app-from-sdist` | `build_wheel` over that archive | a wheel, installed |

The editable reads its code from `$PYDD_EDITABLE_ROOT/src`, and follows an
edit of the tree. The other form holds the code in the environment.

### `workspace`

`[manifest] members` of `uv.lock` names packages, the root included.
`[tool.uv.workspace] members` of `pyproject.toml` names directories.
`uv.nix` reads the first list, because a selection names packages. A lock of
one project has no `[manifest]`, and `uv.nix` takes the name of the project.

The checks build two selections of the one lock: every member, and `ws-core`
alone, which depends on nothing. In `workspace-core-sdist`, `ws-core` installs
from its archive and `ws-cli` stays an editable.

An editable member redirects at its own directory,
`$PYDD_EDITABLE_ROOT/packages/ws-core/src`, and not at the top of the
workspace.

**The archive of a member does not hold the workspace.** `[tool.uv.sources]`
is a table of uv, and no index reads it. So a user who installs `ws-cli` from
an index gets `ws-core` from that index too.

### `binary-app`

The lock has six `pyzmq` 27.1.0 wheels for Linux on x86-64, and none of them
names CPython 3.14:

```text
pyzmq-27.1.0-cp312-abi3-manylinux_2_26_x86_64.manylinux_2_28_x86_64.whl
pyzmq-27.1.0-cp313-cp313t-manylinux_2_26_x86_64.manylinux_2_28_x86_64.whl
pyzmq-27.1.0-cp314-cp314t-manylinux_2_26_x86_64.manylinux_2_28_x86_64.whl
```

The other three are the same for musl. `cp313t` and `cp314t` are the
free-threaded builds, another ABI. The first one fits: a `cp312-abi3` wheel
runs on CPython 3.12 and later (PEP 384).

`binary-nixpkgs` builds the same project with `pyzmq` from nixpkgs. The wheel
brings a copy of libzmq in `site-packages/pyzmq.libs`, and `auto-patchelf`
fixes it. The package of nixpkgs links the store's own zeromq.

### `git-app`

`flit_core` has its backend in its own tree: `backend-path = ["."]`, with an
empty `requires`. The lock names a commit and no file, so `uv.nix` fetches the
commit during evaluation, and not the tag.

### `vendored-app` and `local-index`

uv writes a file of this machine in two shapes. A `path` source has the path
on the source, and the hash on the row. A registry that is a directory has
the directory on the source, the file name on the row, and no hash. The README
of each project shows its lock.

In `local-index`, the local index is the default index, and PyPI the second.
A `tool.uv.sources` entry that names the index makes uv write the absolute
path of the index into the lock.

`vendor/` and `index/` hold small files that no index serves, so they are in
this repository.

### `native-app`

The project declares its tools in `[tool.pydd.build-tools]`: a compiler for
`psutil`, and also `pkg-config` and `libffi` for `cffi`. A node runs no setup
hook, so the entry names `libffi.dev` for the header and `libffi` for the
library. [`cffi` builds without `pkg-config`](../../docs/facts.md#fact-pkg-config)
too.

`native-host` builds the same project, with `psutil` from a function of
`builders`.
