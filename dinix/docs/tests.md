# Tests

`dinit-check` reads a configuration. It cannot say whether the container comes
up. That takes running one:

```
nix build --file ./dev.nix checks                       # all but the slow ones
nix build --file ./dev.nix checksExtended               # the slow ones
nix build --file ./dev.nix containerTest rootlessTest   # in a build sandbox
nix run   --file ./dev.nix containerTest.driver         # outside it
```

`checks` is the collections in every mode and the container tests, under one
name, which is what CI builds. A collection added under `tests/collections`
joins it by existing. The container modes of a collection that takes over a
minute are in `checksExtended`, which CI builds on a schedule: `dev.nix` lists
them in `extendedCollections`. `checksExtended` also runs four of the tests on krun and on
QEMU, which need KVM: `backendChecks` in `dev.nix` lists them.

The test boots a guest with
[vivarium](https://github.com/nixidae/vivarium), runs podman in
it, loads the nix2container image whose entrypoint is `containerWrapper`, and
asserts against the running container. The guest kernel is User-Mode Linux, so
this needs no KVM, no root and no tap devices, and the default form runs inside
a Nix build sandbox.

The container gets the shape Kubernetes gives one: a read-only root filesystem,
a tmpfs where something has to be written, and the user database mounted a file
at a time. `tests/openssh.py` is the script and `tests/container.nix` is the
configuration under test.

## Add a service, and test it

A **collection** is a dinix configuration plus what to ask the container that
runs it. `tests/collections/<name>.nix` is the whole of it — services, the
writable paths they need, and a list of commands with the output each must
produce. `dev.nix` finds the file by being in that directory:

```
nix build --file ./dev.nix collections.redis
```

No Python. Every collection gets the same lifecycle assertions for free: the
image loads, dinit answers on its control socket, every service reaches
`started`, none of them failed while the checks ran, and SIGTERM stops the
container inside a grace period.

`redis.nix` is a service ported from
[services-flake](https://github.com/juspay/services-flake), and
[Porting](porting.md) is how to port the next one — from there or from
[devenv](https://github.com/cachix/devenv), the other library of service
modules.

## The OpenSSH test

It runs twice against two images, because sshd decides by its own uid whether
it separates privileges and dinix renders a different configuration for each.
`rootlessTest` adds `tests/rootless.nix` and `podman run --user 1000:1000`, and
checks that the login arrives as uid 1000 and that no `/var/empty` was made.

It checks nine things:
`dinix-init` makes its directories on mounts that arrive 1777; `sshd-keygen`
runs before sshd with no shell in the image; a key login reaches a command; a
`buffer` service stays out of the collected stream and its output is in the
buffer; `/var/empty` ends up 0755; stopping a critical service stops the
container; the same image without the volume `mustExist` names stops and says
which; `dinix-init` refuses a symlink planted where a `dirs` entry goes; and
SIGTERM stops the container well inside a grace period.
