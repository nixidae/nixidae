# havsorm

Salt states written in Nix. havsorm is a Salt extension that adds a
`#!nix` renderer. huggorm evaluates the SLS file in the Salt process, so
a minion needs no Nix daemon and no `nix` command.

```nix
#!nix
{ grains, pillar, ... }:
{
  "motd-${grains.id}"."file.managed" = [
    { name = "/etc/motd"; contents = "role: ${pillar.role}\n"; }
  ];
}
```

It also has pillar from a Nix file, and states for the Nix store, systemd units
from the store and NixOS hosts.

```console
$ nix build --file https://github.com/nixidae/havsorm/archive/main.tar.gz packages.saltEnv
$ ./result/bin/salt-call --local havsorm.eval '1 + 1'
```

The documentation is at [nixidae.org/havsorm](https://nixidae.org/havsorm/):
getting started, guides for states, pillar, packages, NixOS hosts, reactors and
Uyuni, and a reference of every state and function.
