# Getting started

kappy is a Python library. `lib.overlay` adds it to a pyproject package set,
and `lib.projectRoot` tells the set where kappy declares its dependencies.

## Build an environment

Put this in `env.nix`. pynix's set resolves kr8s to the version that
kappy tests against:

```{literalinclude} getting-started/env.nix
:language: nix
```

Add your own project to `projectRoots` and to the overlay, and kappy
resolves in the same set as your dependencies.

## Apply a generation

kappy has no labels and no field manager of its own. You name them in each
call. Put this in `apply.py`:

```{literalinclude} getting-started/apply.py
:language: python
```

```console
$ nix build --file env.nix
$ ./result/bin/python apply.py
```

The call applies the ConfigMap to the cluster that your kubeconfig selects,
and labels it `example.com/environment=dev`. A later call with the same
environment deletes each labelled object that it does not apply.

`kappy.testing.FakeApi` stands in for the cluster in a test:
`api=FakeApi().as_api()`.
