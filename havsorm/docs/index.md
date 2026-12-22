# havsorm

Salt states written in Nix. havsorm is a Salt extension that adds a
`#!nix` renderer, Nix pillar, and states for the Nix store and NixOS
hosts. [huggorm](https://nixidae.org/huggorm/) evaluates the SLS file in the
Salt process, so a minion needs no Nix daemon and no `nix` command.

```{toctree}
:maxdepth: 1
:caption: Start

getting-started
```

```{toctree}
:maxdepth: 1
:caption: Guides

sls
pillar
packages
nixos
reactors
uyuni
```

```{toctree}
:maxdepth: 1
:caption: Reference

states
modules
grains
renderer-and-pillar
configuration
```

```{toctree}
:maxdepth: 1
:caption: Contributing

contributing
```
