# Getting started

`packages.huggorm` is a Python package for the interpreter of the `pkgs`
you pass. Put it in a Python environment.

## Build an environment

Put this in `env.nix`:

```{literalinclude} getting-started/env.nix
:language: nix
```

huggorm compiles against the newest Nix release in that `pkgs`, with patches of
its own. The first build compiles that Nix too. The
[binary cache](https://nixidae.org/repo/cache.html)
has both, for the nixpkgs that nixidae pins.

## Add a path to a store

Put this in `hello.py`. `dummy://` is a store in memory, so it needs no
daemon. It is read-only unless you say otherwise:

```{literalinclude} getting-started/hello.py
:language: python
```

```console
$ nix build --file env.nix
$ ./result/bin/python hello.py
/nix/store/...-hello
```

`huggorm.Store("auto")` opens the store that your Nix configuration names,
usually the daemon. huggorm reads nix.conf only after a call of `huggorm.load_config()`:
[Evaluate Nix](evaluate.md#use-the-settings-of-nix-conf) says what it applies.

## Next steps

- [Evaluate Nix](evaluate.md): expressions, functions, flakes and builds.
- [Use a store](quickstart.md): path information and the closure graph.
- [Async, threads and processes](async.md): the async classes, servers and workers.
