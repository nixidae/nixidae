# dinix

Build [dinit](https://davmac.org/projects/dinit) service configurations with
the NixOS module system.

dinix renders a directory of services, checks it with `dinit-check` when it
builds, and wraps `dinit` so that it finds the directory with no arguments. Its
main use is to run several processes in one container image that is built from a
Nix closure. The same configuration also runs under your own user, and as the
init of a virtual machine.

```{toctree}
:maxdepth: 1
:caption: Start

demos
getting-started
```

```{toctree}
:maxdepth: 1
:caption: Guides

services
containers
logging
filesystem
openssh
user
examples
```

```{toctree}
:maxdepth: 1
:caption: Reference

options
service-modules
```

```{toctree}
:maxdepth: 1
:caption: Contributing

porting
tests
```
