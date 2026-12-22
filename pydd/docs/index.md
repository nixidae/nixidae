# pydd

pydd builds a Python, Cargo or npm project from its lock file, with one
derivation for each package. A *planner* reads the lock while Nix builds,
and writes those derivations. So you generate no Nix file, and only the files
that the plan chooses are downloaded.

You can also write a planner of your own, in Python or in any other language.

```{toctree}
:maxdepth: 2
:caption: Start

getting-started
```

```{toctree}
:maxdepth: 2
:caption: Guides

guides/python
guides/change-a-package
guides/cargo
guides/npm
guides/planner
```

```{toctree}
:maxdepth: 2
:caption: Reference

reference/python
reference/overrides
reference/cargo
reference/npm
reference/library
```

```{toctree}
:maxdepth: 2
:caption: Explanation

modes
architecture
python
rust
node
facts
```

```{toctree}
:maxdepth: 2
:caption: Contributing

contributing
```
