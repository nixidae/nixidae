# Getting started

`packages.saltEnv` is a Python with Salt and havsorm. Its `bin/` holds
`salt-call`, `salt-minion` and the other Salt commands. Nix builds it. havsorm and
huggorm are not on PyPI yet, so `salt-pip install havsorm` does not work.

## Build Salt with havsorm

Put this in `env.nix`:

```{literalinclude} getting-started/env.nix
:language: nix
```

The first build compiles huggorm and the Nix it links. The
[binary cache](https://nixidae.org/repo/cache.html) has both, for the nixpkgs
that nixidae pins.

## Apply a state written in Nix

A masterless minion needs one configuration file. Put this in
`conf/minion`:

```{literalinclude} getting-started/conf/minion
:language: yaml
```

Put the state in `srv/hello.sls`. The function gets the minion's grains:

```{literalinclude} getting-started/srv/hello.sls
:language: nix
```

Apply it:

```console
$ nix build --file env.nix
$ ./result/bin/salt-call --local --config-dir conf state.apply hello
local:
----------
          ID: greeting
    Function: test.succeed_without_changes
        Name: hello from Linux
      Result: True
```

## Next steps

- [](sls.md) explains the function's arguments, and how to call Salt from Nix.
- [](nixos.md) runs a minion with havsorm as a NixOS service.
- [](packages.md) installs programs from a Nix store on any Linux.
