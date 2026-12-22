# nixvenv

A real Python venv from nixpkgs packages. `sys.prefix` and `sys.executable`
are the venv, a subprocess of `sys.executable` sees the same packages, and
no `PYTHONPATH` is set. Every tool that asks Python where its packages are
gets the same answer as the interpreter.

It also builds projects that have a `pyproject.toml`, with every dependency
from nixpkgs and no lock file.

```{toctree}
:maxdepth: 1
:caption: Start

getting-started
```

```{toctree}
:maxdepth: 1
:caption: Guides

package
application
develop
```

```{toctree}
:maxdepth: 1
:caption: Reference

reference
```

```{toctree}
:maxdepth: 1
:caption: Explanation

why-a-venv
```
