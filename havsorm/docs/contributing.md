# Tests

`nix build --file . checks.suite` lints, checks the types and runs the unit tests.
`checks.bundle` renders states with the Salt bundle of Uyuni.

`nix build --file . checks.fleet` runs a fleet on vivarium: a master and two
NixOS web minions on QEMU, an openSUSE web minion and a NixOS load
balancer on UML. The master serves a signed binary cache, and every
deploy substitutes from it. Each phase is one scenario:

- `bootstrap`: salt-ssh installs the openSUSE minion with a `#!nix`
  state, as Uyuni bootstraps a client.
- `nix-on-suse`: `havsorm.store_present` installs Nix on openSUSE and
  starts its daemon.
- `nixos`: a switch, a grain target, a rollback, and a deploy from an
  event through a `#!nix` reactor.
- `rolling`: the orchestration that [](nixos.md) shows.
- `service`: `havsorm.unit` runs one Nix-built web server on NixOS and
  openSUSE. A load balancer builds its haproxy config in Nix from the
  mine, with `salt "mine.get"`, and stops sending to a minion that leaves
  the mine.
- `heal`: a service beacon sees the web server stop on openSUSE, and a
  `#!nix` reaction starts it again.

`tests/fleet/cache-key` is a test key: its secret is in the repository.
