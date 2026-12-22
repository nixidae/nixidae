# modiff

Edit a Nix module configuration in the terminal, and see everything that the
edit changes: each option with a new value, the module that set it, and the
derivations that Nix builds again. It works on NixOS, home-manager, easykubenix
and any other `evalModules` result.

**Documentation: <https://nixidae.org/modiff/>**

![modiff after an edit that turns on OpenSSH](docs/pictures/cascade.svg)

Run it on a built-in NixOS configuration, with one edit made:

```sh
nix run --file https://github.com/nixidae/modiff/archive/main.tar.gz \
  packages.default -- --set services.openssh.enable=true
```

Or on your own:

```sh
nix run --file https://github.com/nixidae/modiff/archive/main.tar.gz \
  packages.default -- --nixos /etc/nixos/configuration.nix
```

Press `?` for the keys.

## Develop

Work happens in [nixidae/nixidae](https://github.com/nixidae/nixidae), and issues
go there. From `modiff/`:

```sh
nix-shell --run pytest
nix-shell --run 'ruff check && ruff format --check && zuban mypy'
nix-shell --run 'python docs/pictures.py'   # the pictures of the site
```

The same checks in the Nix sandbox, from the files the package tracks:

```sh
nix build --file . checks.pytest checks.lint checks.format checks.types
```

## Licence

Apache-2.0. See [LICENSE](LICENSE).
