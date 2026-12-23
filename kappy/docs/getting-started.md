# Getting started

kappy is a Python library. It needs Python 3.13 or later and a kubeconfig.

## Install it

kappy uses kr8s methods that the release on PyPI does not have yet, so name the
fork of kr8s in the same command:

```console
$ pip install \
    "kappy @ git+https://github.com/nixidae/kappy#subdirectory=kappy" \
    "kr8s @ git+https://github.com/nixidae/kr8s@octopus-good"
```

With Nix, build an environment. `lib.overlay` adds kappy to a pyproject.nix
package set, and `lib.projectRoot` tells the set where kappy declares its
dependencies. Put this in `env.nix`:

```{literalinclude} getting-started/env.nix
:language: nix
```

pynix's set resolves kr8s to the fork. Add your own project to `projectRoots`
and to the overlay, and kappy resolves in the same set as your dependencies.
`nix build --file env.nix` puts the interpreter in `result/bin/python`.

## Apply a set of objects

kappy has no labels and no field manager of its own. You name them in each
call. Put this in `apply.py`:

```{literalinclude} getting-started/apply.py
:language: python
```

```console
$ python apply.py
```

The call applies the ConfigMap to the cluster that your kubeconfig selects,
and labels it `example.com/environment=dev`.

Now rename the ConfigMap in the file and run it again. kappy applies the new
one and deletes the old one, because the old one has the label and is not in the
set. [](how-an-apply-works.md) says what a prune can delete and what it never
deletes.
