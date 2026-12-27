# Getting started

You need Nix and a terminal.

## Run it on the built-in configuration

```sh
nix run --file https://github.com/nixidae/modiff/archive/main.tar.gz packages.default
```

The first run compiles huggorm, the binding to Nix, unless you use the
[binary cache](https://nixidae.org/repo/cache.html).

With no arguments, modiff loads a minimal NixOS configuration from the
`<nixpkgs>` of your `NIX_PATH`. The first evaluation takes some seconds.

Press `a`. Type `services.openssh.enable`, press `tab`, type `true` and press
`enter`. [](read-an-edit.md) explains what you see. Press `?` for the keys and
`q` to quit.

`--set` makes the same edit at the start. The pages from here on write `modiff`
for the program in `packages.default`:

```sh
modiff --set services.openssh.enable=true
```

## Your NixOS configuration

Give it the module that you give to NixOS:

```sh
modiff --nixos /etc/nixos/configuration.nix
```

`--nixpkgs` takes another nixpkgs than `<nixpkgs>`, as a path. It does not apply
to `--expr`, which names its own nixpkgs.

A configuration that a flake makes is an expression:

```sh
modiff \
  --expr '(builtins.getFlake (toString ./.)).nixosConfigurations.myhost' \
  --force config.system.build.toplevel.drvPath
```

`--expr` takes any `evalModules` result. `--force` names what modiff evaluates
in it. An option that this evaluation does not read is not compared, so name the
path of the thing that you build. Give `--force` again for a second path. Without
`--expr`, modiff always evaluates `config.system.build.toplevel.drvPath` and
refuses `--force`.

## Your home-manager configuration

```sh
modiff \
  --expr 'import <home-manager/modules> {
    pkgs = import <nixpkgs> { };
    configuration = ./home.nix;
  }' \
  --force config.home.activationPackage.drvPath
```

## Any other modules

This file is a complete `evalModules` call. It shares nothing with NixOS:

```{literalinclude} getting-started/configuration.nix
:language: nix
```

```sh
modiff --expr 'import ./configuration.nix' --force config.unit.drvPath --set port=9000
```

The edit changes three options: `port`, `url` that reads it, and `unit` that
reads `url`. The derivation `hello.service` builds again.

## Keep the edits

Press `w`, and give a file name: `modiff-edits.nix` in the current directory is the
proposal. modiff writes the edits that are on to it, as one module. Add the file to
the `imports` of your configuration.
