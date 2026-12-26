# Architecture

This page is for a person who changes huggorm.
[Getting started](getting-started.md) shows how to use it.

A build generates the bindings, and everything directly above them, from one
declaration for each Nix class. The declaration decides four surfaces:

- the C++ binding, through nanobind;
- the type stubs;
- the wire policy, which says how a value goes to a server;
- the async classes, which run in process or against a server.

You add a type or a method in one declaration. If the generator cannot
express it, change the declaration language or the emitter. Do not write a
wrapper by hand.

## The packages

Each package is a directory in `packages/`.

| Package | Holds |
| --- | --- |
| `packages/huggorm-dsl/` | The declaration language, and the reader of a declaration. |
| `packages/huggorm-decl/` | The declarations, and the C++ helpers they name. |
| `packages/huggorm-gen/` | The typed model, and the two emitters that read it. |
| `packages/huggorm-bindings/` | The build of the compiled extensions. |
| `packages/huggorm-generated/` | The build of the generated Python package. |
| `packages/huggorm/` | The hand-written layer: sessions, server, client, codec. |
| `packages/nix-tcp-store/` | A Nix plugin for `tcp://` stores, in C++. |

`huggorm-dsl` depends on no declaration and no emitter. The two build
packages hold no binding code of their own: each `setup.py` runs an emitter
and packages the output. Neither build needs the other. A change to the
Python surface does not wait for a C++ compiler.

### The language

- `huggorm_dsl/declare.py` holds the words that a declaration uses.
- `huggorm_dsl/read.py` reads one declaration.
- `huggorm_dsl/corpus.py` reads a set of declarations, each file one time.
- `huggorm_dsl/shapes.py` holds the shapes that a declaration and the runtime
  share.

The reader uses each file in two ways. It imports the file, so that Python
resolves a branch on `NIX_VERSION`. It also parses the file, for the C++ in
the method bodies and the order of the methods. No method body runs, so a
declaration can name a C++ type that this machine never compiled.

### The declarations

`huggorm_decl/decl/` has one file for each Nix class, with the name of its
header: `nix/store/path-info.hh` is `decl/pathinfo.py`. Good files to read
first:

- `decl/hash.py` is a value that crosses the wire as its parts.
- `decl/store.py` is an object that stays on the server behind a handle.
- `decl/eval.py` is the largest, and shows objects that belong to one thread.

`decl/words.py` and `decl/log.py` are vocabularies: enums whose members are
the strings that Nix parses. They compile to nothing. `decl/errors.py`
declares the exceptions.

`huggorm_decl/__init__.py` lists every declaration. The build stops when a
file in `decl/` is in no list, or in two.

`huggorm_decl/cpp/` holds the C++ helpers. A helper is infrastructure that
generated code calls, such as a garbage collector root in `cpp/eval.hpp`.
`cpp/README.md` gives the rule for what can be a helper.

A Python class can override methods of some C++ classes: the store in
`decl/layered_store.py`, the source tree in `decl/source_accessor.py`, and the
byte streams in `decl/serialise.py`. `@virtual` marks each such method.

### The generator

`huggorm_gen/ir.py` resolves the declarations into the typed model. Every
later stage reads that model. Read it first.

`huggorm_gen/contracts.py` holds the rules that the build enforces on the
model.

`huggorm_gen/cppgen/` writes the compiled package:

- `cppgen/generate.py` is the entry point.
- `cppgen/nbemit.py` writes the nanobind C++, and `huggorm_gen/cxx.py` spells
  the C++ types.
- `cppgen/pyenum.py` writes the enums.
- `cppgen/pyerrors.py` writes the exceptions, and the C++ that raises them.
- `cppgen/pyinit.py` writes the `__init__` module.

`huggorm_gen/pygen/` writes the Python package:

- `pygen/generate.py` is the entry point.
- `pygen/emitter.py` turns the model into Python syntax trees.
- `pygen/spell.py` writes each type name, and finds the imports.
- `pygen/fmt.py` formats the output with ruff.
- `pygen/frontdoor.py` writes `huggorm/__init__.py` and `huggorm/aio.py`.

`huggorm_gen/payload/` is hand-written Python that ships in the generated
package:

- `payload/_runtime.py` runs each call on the right thread.
- `payload/_callspec.py` describes one call.
- `payload/_wiretypes.py` holds the facts about a type that the build and the
  codec share.
- `payload/_shapes.py` lets the generator import the shapes.

### The hand-written layer

| Module | Does |
| --- | --- |
| `huggorm/session.py` | Opens stores and evaluators, and closes them with a block. |
| `huggorm/launch.py` | Starts a server for one session. |
| `huggorm/server.py` | Answers calls from the generated call tables. |
| `huggorm/remote.py` | The client of a server. |
| `huggorm/lifecycle.py` | Leases of remote objects: detach, and claim again. |
| `huggorm/protocol.py` | The frames on the socket, and the check that both ends run the same build. |
| `huggorm/codec.py` | Values as msgpack. It names no Nix type. |
| `huggorm/transport.py` | The byte streams: a Unix socket, or SSH. |
| `huggorm/walk.py` | Reads or builds a whole value in one call. |
| `huggorm/logbus.py` | Gives one log subscription to many readers. |
| `huggorm/watch.py` | Finds the evaluations that a changed file makes old. |
| `huggorm/warm.py` | Evaluates before a client asks. |

The [API reference](api/index) has what `import huggorm` exports. The docstring at the
top of each other module says what it does.

## How to add a method

1. Add the method to the declaration in `huggorm_decl/decl/`, with
   annotations and a docstring.
2. When Nix has no function with that shape, write the C++ as a `Cxx(...)` in
   the method body. The build log counts the methods with such a body.
3. Add a test in `packages/huggorm/tests/`. Add one to
   `tests/test_remote.py` when the method crosses the wire.
4. Read the generated C++ and Python before you compile them:

   ```console
   $ nix build --file . internal.bindings-src --no-link --print-out-paths
   $ nix run --file . internal.show -- surface
   ```

Read the Nix source for the behaviour of the function. This prints its path:

```console
$ nix build --file . internal.nix.src --no-link --print-out-paths
```

A Nix version can change a class. The declaration then branches on
`NIX_2_35`, `NIX_2_36`, `NIX_2_37` or `DETERMINATE`. `nix/versions.nix` lists
the Nix versions that huggorm builds, and the patches on each one.

## Commands

Run these from `huggorm/`.

| Command | Does |
| --- | --- |
| `nix run --file . internal.check` | Runs ruff, zuban and clang over the working tree. |
| `nix build --file . checks.lint-types` | Does the same in the sandbox. |
| `nix build --file . checks.suite` | Runs the tests that need no real store. |
| `nix run --file . internal.test` | Runs every test, outside the sandbox. |
| `nix run --file . internal.test -- -k closure -x` | Passes arguments to pytest. |

`internal.test` uses `huggorm` from the working tree. You can test an edit
there without a build. The two generated packages come from the store.

A test that needs a real store has the marker `@pytest.mark.live`. The
sandbox has no daemon, so `checks.suite` does not run those tests.

The generator has its own tests in `packages/huggorm-gen/tests/`.

## What the build refuses

The generator stops with an error for each of these:

- a parameter with a type that the model cannot resolve;
- a method that returns a container of objects that stay on the server;
- an object that runs on any thread, and returns an object that belongs to
  one thread;
- a value that crosses the wire with no declared fields, or with a field that
  cannot cross;
- a method that returns an object with no async or remote form, on a class
  that has one.

The C++ compiler is a check too. An emitter that writes a wrong type makes a
build that fails, not a binding that gives wrong answers.

To prove a check, break the thing that it guards and see it fail.

## What huggorm leaves out

**No models for settings or store addresses.** Settings are
`dict[str, str]`, and a store address is a string. Typed models need
pydantic, and its import makes each command start more slowly.

**No set of extra builtins.** `EvalState.register_primop` adds a builtin. The
program that uses huggorm decides which ones to add.
