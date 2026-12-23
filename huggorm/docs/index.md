# huggorm

Nix, from Python. huggorm binds libstore, libexpr and libflake through
nanobind. Each call has a sync form and an async form, and the async
form also runs in a worker process or on another host.

Questions and talk about bindings to Nix, in any language, go to the Matrix
room [#nix-bindings:nixos.org](https://matrix.to/#/#nix-bindings:nixos.org).

```{toctree}
:maxdepth: 1
:caption: Start

getting-started
```

```{toctree}
:maxdepth: 1
:caption: Guides

evaluate
quickstart
async
```

```{toctree}
:maxdepth: 1
:caption: Reference

api/index
```

```{toctree}
:maxdepth: 1
:caption: Explanation

threads
```

```{toctree}
:maxdepth: 1
:caption: Contributing

architecture
```
