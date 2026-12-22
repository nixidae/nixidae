# Facts that pydd depends on

Each entry is a behaviour of Nix, uv or a Python tool that pydd's code relies
on. When one of these changes, the code beside it changes too. Each names the
source that shows it, or the measurement.

The lines are those of Nix master at 2.37.0, uv 0.12.22, `packaging` 26.2 and
the nixpkgs that pydd builds with, read on 2026-12-22. A line moves; the
function keeps its name.

## Nix: planners

(fact-names)=
### A planner has the name of its root

A planner that submits `hello.drv` is itself named `hello.drv`. Three checks
make that so:

- The store parses every object whose name ends in `.drv`
  (`LocalStore::addValidPath`, `src/libstore/local-store.cc:761`).
- A derivation may end in `.drv` only when it makes one text-hashed file
  (`src/libexpr/primops.cc:1823`).
- An output must have the name of its derivation (`checkOutputs`,
  `src/libstore/build/derivation-check.cc:109`), and the method that the
  derivation declares (line 54). A derivation is hashed as text, so a planner
  sets `outputHashMode = "text"`.

(fact-allowlist)=
### What a `builder-rpc-v0` planner may ask the daemon

Only the `Add…` operations, `SubmitOutput`, `AddTempRoot` and `IsValidPath`
(`performOp`, `src/libstore/daemon.cc:332`). Any other operation gives
`Operation 10 not allowed inside derivation`. So in a planner:

| This fails | because it asks for |
| --- | --- |
| `builtins.storePath` (`primops.cc:2026`), `builtins.appendContext` (`primops/context.cc:276`) | `EnsurePath`, operation 10 |
| import from derivation, whatever `allow-import-from-derivation` says | `BuildPaths`, operation 9 |
| an import of nixpkgs | `QueryPathInfo`, operation 26 |

`lib/modes/evaluate.nix` attaches the context from Python for this reason.
recursive-nix allows all three.

`SubmitOutput` takes a store path only, not the output of another derivation
(`src/libstore/unix/build/unix-derivation-builder.cc:800`, NixOS/nix#12727).

(fact-candidate)=
### A `.drv` can be an input while its output stays unbuilt

`unsafeDiscardOutputDependency` puts the `.drv` and every `.drv` below it in
the sandbox, and builds nothing. A node may then name it, and Nix builds or
downloads it. `pydd.candidate` and `fromNixpkgs` rest on this.

A package from nixpkgs keeps its identity, so it comes from the cache.
Measured with `hello`: 605 `.drv` files in the sandbox, no output.

(fact-own-writes)=
### A planner cannot read what it wrote

A path that a builder adds is not visible in its own sandbox.
`builtins.outputOf` reads the `.drv` (`prim_outputOf`, `primops.cc:2537`), so
it fails on one that the same planner wrote:

```text
error: opening file "/nix/store/…-idna-3.18.drv.drv": No such file or directory
```

So the host makes the planner of each source distribution, and gives it to
the outer planner as a candidate.

(fact-levels)=
### A list is a memo, and a function is not

Nix evaluates an element of a list once, and the body of a function at each
call. The planners of source distributions nest, `sdistPlannerDepth` levels
deep, and each level needs the one below. As a function that costs
n<sup>depth</sup>; as a list it costs n × depth. Measured on 5 source
distributions, at depth 5: 2.83 s against 0.98 s.

A chain of build backends longer than `sdistPlannerDepth` fails in the
planner at the end of the chain, not in the first one:

```text
error: link_c-1.0.0.tar.gz needs a planner, and the menu has none.
       A chain of source distributions ran past `sdistPlannerDepth` of planner.nix.
```

(fact-menu-file)=
### A menu in a file costs one reference, and in a variable one for each planner

Every path in a planner's environment is a reference of that planner. With
109 planners that read one menu, a file for each level took the count from
57176 references to 3011. Linux also refuses a variable over 128 KiB, so
`mkPlanner` passes a large menu with `passAsFile`.

(fact-meta)=
### A dynamic output is a string, with no `meta`

`builtins.outputOf` gives a string that holds a placeholder.

| Command | Answer |
| --- | --- |
| `nix run --expr 'builtins.outputOf p "out"'` | `attribute 'type' does not exist` |
| the same path in a hand-written derivation set | `path "/0a988..." is not in the Nix store` |
| `nix build --expr 'builtins.outputOf p "out"'` | works |

So `lib/core/root.nix` puts a small derivation of links around it. That costs
one path, and gives `meta`, `override` and `overrideAttrs`.

(fact-features)=
### A download needs no system feature

Nix compares `requiredSystemFeatures` only when it builds
(`src/libstore/build/derivation-building-goal.cc:438`), after substitution
failed. So a machine that takes the environment from a cache needs no
`recursive-nix`. It needs `dynamic-derivations`, because `outputOf` is a part
of the language.

`nix build --dry-run` cannot list the graph: `Ignoring dynamic derivation …
while querying missing paths` (`src/libstore/misc.cc:198`). That warning is
harmless.

(fact-2-34)=
### Nix 2.34 refuses a path that refers to itself

An installed wheel holds `.pyc` files, which name their own store path. Nix
2.34 computes the hash of such a content-addressed path without the offsets
of the references, so an import from 2.35 fails with `ca hash mismatch`. Nix
2.35 passes the offsets (`src/libstore/references.cc:81`).

(fact-toml-dates)=
### `builtins.fromTOML` refuses a date

Without the experimental feature `parse-toml-timestamps`, it fails with
`Dates and times are not supported` (`src/libexpr/primops/fromTOML.cc:148`).
PEP 751 writes `upload-time` as a date, so `pylock` needs the feature.

## Lock files

(fact-build-system)=
### No lock file records a build backend

`uv.lock` and `poetry.lock` have no `[build-system]` of any package. It is in
the archive, which no evaluation has read. So each source distribution gets a
planner of its own, and pydd's own lock (`lib/python/build-systems`) supplies
the common backends.

(fact-uv-walk)=
### How uv resolves its own lock

`to_resolution` (`crates/uv-lock/src/lock/installable.rs:127`) walks the edges
from the roots, and looks each one up. `pydd.python._uvlock` does the same.

- **An edge names one entry.** It carries the version and the source when two
  entries have one name (`crates/uv-lock/src/lock/mod.rs:10072` is the
  refusal). Two entries can have the same name *and* version, from two
  indexes, so the source is a part of the identity.
- **A marker assumes `requires-python`** (`SimplifiedMarkerTree`,
  `crates/uv-distribution-types/src/requires_python.rs:588`). So the reader
  checks the Python version before it reads any marker.
- **A marker can encode a conflict**, as `extra == 'extra-7-example-foo'`
  (`encode_package_extra`,
  `crates/uv-resolver-types/src/universal_marker.rs:656`). An empty `extra`
  gives such a marker a wrong answer, so pydd refuses the edge.
- A project with a dynamic version has no `version` key.

(fact-stale)=
### What makes a uv lock stale

`Lock::satisfies` (`mod.rs:4180`) has 25 answers (`SatisfiesResult`, line
6087). pydd compares two things:

- **The requirements**: the name, the extras and the specifier. uv simplifies
  each marker before it compares (`normalize_requirement`,
  `requirements.rs:104`), and pydd cannot, so an edit of a marker passes.
- **The members of the workspace**, by the rules of `collect_members_only`
  (`crates/uv-workspace/src/workspace.rs:1185`). A lock of one project lists
  no members (`crates/uv/src/commands/project/lock_target.rs:199`).

`uv lock --check` is the only mode of `uv lock` that fails on a stale file and
writes nothing, so `uvCheck` uses it. It costs 27 ms, and takes the whole
project as an input.

(fact-artifacts)=
### Where uv writes the location of a file

A wheel row has a `url`, a `path` or a `filename` (`WheelWireSource`,
`mod.rs:9098`).

| Source | The file is |
| --- | --- |
| an index on the network | the row's `url` |
| an index that is a directory | workspace root, then the index path, then the row's `path` (`mod.rs:9029` for a wheel, `mod.rs:7138` for an sdist) |
| `path = "vendor/x.whl"` | the source's path; the row has the name or nothing |
| `url` | the source's `url`; the `sdist` table has the hash |

A row of a directory index has no hash, so `uv.nix` copies the file with
`builtins.path`.

(fact-git)=
### A git source is fetched during evaluation

uv records the commit, and no hash of the tree. So there is no fixed-output
derivation to defer, and `builtins.fetchGit` runs for each git source of the
lock, installed or not. A hash of the tree in `uv.lock` would remove the cost.

The commit is the fragment of the URL (`locked_git_url`, `mod.rs:8718`). pydd
takes `subdirectory`, and refuses `path` and `lfs`: each would build something
else than uv installs.

(fact-menu-cost)=
### A fetch for every file of a lock is cheap

The planner chooses, so evaluation makes a `fetchurl` for each file and
filters nothing. Measured on a lock with 1838 files: 632 KB of menu, 1.2 s
warm. The largest set of locks measured had 1911 packages, and up to 98 source
distributions in one lock.

(fact-pep751)=
### A `pylock.toml` is one selection

uv resolves the extras and the groups when it exports, and writes no
`dependencies` and no declaration. So `pylock` takes no `extras`, and sees no
stale file. The file keeps every wheel, so the planner still chooses by
platform.

## Python packages

(fact-markers)=
### A marker key that is missing describes the wrong machine

`Marker.evaluate` fills a missing key from the interpreter that runs
(`packaging/markers.py:459`, `default_environment`, line 295). A planner plans
for another machine, so it passes all eleven keys. No build knows the kernel
of the machine that runs the result, so `platform_release` and
`platform_version` are empty.

(fact-tags)=
### Ask `packaging` for the tags of a target

`cpython_tags` (`packaging/tags.py:325`) takes the version and the platforms
as arguments, and yields the tags in pip's order. It includes `cp312-abi3` for
Python 3.14: a stable-ABI wheel runs on every later CPython. Two wheels can
still tie, and the build tag decides (PEP 427), as in uv
(`find_best_wheel`, `mod.rs:7200`).

(fact-installer)=
### A wheel needs an installer, its own name and a new shebang

Only an installer writes `RECORD` and the console scripts. `installer` reads
the name of the wheel from the file name, and a store path has a hash in front
(`installer/sources.py:195`), so a node links the wheel under its own name.
The shebang names the Python that ran the install, so `make-venv.py` writes
the environment's.

(fact-epoch)=
### Bytecode and archives record the time

`py_compile` writes the source's time, unless `SOURCE_DATE_EPOCH` is set
(`_get_default_invalidation_mode`, `py_compile.py:72`). hatchling reads the
same variable for an sdist. A node runs no stdenv, so `graph.nix` sets it.
Without it a node has a new output path at each build, and everything above
builds again.

(fact-wheel-libraries)=
### A binary wheel names a loader that NixOS lacks

A manylinux executable asks for `/lib64/ld-linux-x86-64.so.2`, so a node runs
`auto-patchelf` on each wheel that is not tagged `any`. The wheel also carries
its own copy of each library. The package from nixpkgs links to the store
instead, which is a reason for `fromNixpkgs`.

(fact-backend-hooks)=
### A backend can ask for more, and only when it is built

hatchling needs `editables` for an editable install, and says so only in
`get_requires_for_build_editable` (`hatchling/build.py:61`). To call that
hook, the backend must exist. So each source build has two planners: one
submits the backend, the next one runs its hook. The hooks of mesonpy and
scikit-build-core ask for ninja and cmake only when `PATH` lacks them, so the
hook gets the same `PATH` as the build.

A backend also has dependencies of its own, and `requires` names only the top:
hatchling needs four more packages.

(fact-editable)=
### An editable install is a path

An editable wheel holds a `.pth` file with the directory of the source. In a
build that is a store path. `build-local.py` writes
`os.path.expandvars('$PYDD_EDITABLE_ROOT/src')` in its place, so one
environment serves every checkout. A member of a workspace adds its own
directory.

## Compilers

(fact-cc-wrapper)=
### `NIX_CFLAGS_COMPILE` does nothing in a node

nixpkgs' compiler wrapper reads that variable only after its setup hook ran
(`accumulateRoles`, `pkgs/build-support/wrapper-common/utils.bash:3`), and a
node runs no hook. So `graph.nix` sets `CPPFLAGS` and `LDFLAGS`, which
setuptools appends. It does not set `CFLAGS`, which replaces Python's own
flags.

(fact-debug-info)=
### `-g0` keeps the compiler out of the environment

A library with debug information names each include directory, so its closure
holds gcc, the headers of glibc and every `dev` output. Measured with psutil
and lxml: 546 MB with it, 229 MB with `-g0`. stdenv strips for the same
reason.

(fact-pkg-config)=
### `cffi` builds without `pkg-config`

It asks `pkg-config` first, and then finds `ffi.h` through `CPPFLAGS`. So the
test project `native-app` passes without the tool, and no test covers
`PKG_CONFIG_PATH`.

## Size

(fact-interpreter)=
### The interpreter is the size of an environment

The environment of `tests/projects/pure-app` (rich and three more packages) is
238 MB, and `python3` with its dependencies is 219 MB of it.
`python3.withPackages` gives the same size, to 0.1 %.

| Python | An empty store gets | A store with `pkgs.python3` gets |
| --- | --- | --- |
| `pkgs.python3` | 238 MB | 19 MB |
| the same, with `stripConfig`, `stripIdlelib`, `stripTests` and `stripTkinter` | 160 MB | 82 MB, and a build of CPython |

So change `python` for a container image that holds nothing else, and keep the
default otherwise. `python3Minimal` has no `zlib`, so it cannot open a wheel.

Measured on 2026-08-12 with Python 3.14.6.
