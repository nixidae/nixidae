# Contributing

pydd is developed in [nixidae](https://github.com/nixidae/nixidae), in
`pydd/`. This page is for a change to pydd itself.

## Three layers

The core knows no ecosystem. An ecosystem knows no mode. Modes do not import
each other. A planner's environment holds the core, its ecosystem and its one
mode, so an edit to one does not build the planners of the others.

| Layer | Nix | Python | Holds |
| --- | --- | --- | --- |
| core | `lib/core/` | `src/pydd/core/` | `mkPlanner`, `candidate`, `Derivation`, placeholders, the writers, the wrapper `root.nix` |
| Python | `lib/python/` | `src/pydd/python/` | lock readers, selection, hints, `graph.nix` with each kind of node, build scripts |
| Rust | `lib/rust/` | `src/pydd/rust/` | the planner over cargo's unit graph, and the node's builder |
| npm | `lib/node/` | `src/pydd/node/` | the lock readers, the planner, and the node's builder |
| modes | `lib/modes/` | `src/pydd/modes/` | a renderer in Python, `graph.nix` in huggorm or in `nix eval`, and the host-made nodes of `out` |

`tools/pydd-drv` is the writer for a planner in any language.

## Tests

```console
$ nix build --file . checks.tests
```

This holds pydd's JSON and placeholders to what Nix's own `derivation` makes,
and the Python planner to lock files that uv wrote.

The other suites build real projects. Each runs in a private store with the
Nix that the mode needs, so the daemon of your machine does not matter:

| `nix run --file . internal.…` | Builds |
| --- | --- |
| `test-projects` | the uv projects of `tests/projects`, in nine modes |
| `test-rust` | the Cargo projects of `tests/rust`, in four modes |
| `test-node` | the npm projects of `tests/node`, in five modes |
| `test-live`, `test-rust-live`, `test-node-live` | projects from GitHub, pinned and unchanged |

The private store reads the `nix.conf` of your machine, and takes its
substituters from it. The runner turns `use-cgroups` off and signs nothing, so
these two settings there have no effect.

A suite fails when two modes that build a source the same way give different
paths. After `--`: names of projects, `--modes` with the modes to run, and
`--jobs`. `--pynixd` puts a pynixd in front of each store:

```console
$ nix run --file . internal.test-projects -- pure-app --modes recursive
```

One example, in the private store `~/.cache/pydd/store`, or `$PYDD_STORE`:

```console
$ nix run --file . internal.run -- examples.hello.cli
$ nix run --file . internal.run -- examples.venv.huggorm check
```

`internal.run-released` and `internal.run-recursive` do the same with a
released Nix.

## A tour of the examples

Each directory of `examples/` has a README, with the command and what it
prints. Read them in this order: `hello`, `evaluated`, `nested`, `venv`,
`poetry`, `released`, `graph`, `cargo`, `npm`.
