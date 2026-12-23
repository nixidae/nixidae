# modiff

Edit a Nix module configuration in the terminal, and see everything that the
edit changes. modiff lists each option with a new value, says which module set
it, and names the derivations that Nix builds again.

It works on NixOS, home-manager, easykubenix and any other `evalModules`
result. It never writes to your configuration. It builds nothing, apart from what
Nix must build to evaluate the configuration (import from derivation).

![modiff after an edit that turns on OpenSSH: the options that changed on the left, and the definitions and the value of the firewall's open ports on the right](pictures/cascade.svg)

```{toctree}
:maxdepth: 1
:caption: Start

getting-started
read-an-edit
```

```{toctree}
:maxdepth: 1
:caption: Reference

command
keys
```

```{toctree}
:maxdepth: 1
:caption: Explanation

how-it-compares
```
