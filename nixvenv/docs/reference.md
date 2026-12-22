# Functions

The functions of `lib`. `ps` and `mkApp` need the argument
`sources.pyproject-nix`; `nixvenv` does not.

```{nix-functions} ../nixvenv.nix
:function: nixvenv
```

```{nix-functions} ../mk-app.nix
:function: mkApp
```

```{nix-functions} ../python-set.nix
:prefix: ps.
:names: mkPythonSet nixpkgsRootsFor mkProject mkEditableProject projectSource liftNixpkgsPackage
```
