# Getting started

This repository ships `pynix` as `packages.pynix`. Every command below builds it
from this repository with no flake.

## Run pynix once

```console
$ nix run --file https://github.com/nixidae/pynix/archive/main.tar.gz packages.pynix -- eval --expr '1 + 1'
2
```

The first run compiles huggorm, the binding to Nix, unless you use the
[binary cache](https://nixidae.org/repo/cache.html).

## Install pynix

Add the package to a NixOS configuration. Pass your own `pkgs`, so that
pynix uses your package set:

```{literalinclude} getting-started/configuration.nix
:language: nix
```

home-manager takes the same package in `home.packages`. A flake
configuration takes the same package from
`inputs.pynix.packages.${system}.pynix`.

## Next steps

- {doc}`guides/nix-users` compares it with `nix`.
- {doc}`pynix/index` says how to name what to build.
- {doc}`pynix/configuration` sets a default once, not on each command.
- {doc}`language-server` gives completion and hover in an editor.
