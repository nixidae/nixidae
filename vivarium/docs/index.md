# vivarium

NixOS integration tests, in the spirit of `nixosTest`. You describe some
guests as NixOS modules and write Python that checks them. vivarium boots
the guests, runs your checks and tears everything down.

The default guest is a User-Mode Linux kernel, which runs as an ordinary
process. It needs no `/dev/kvm` and no root, so a test runs in the Nix
build sandbox. A guest can also be a QEMU or libkrun virtual machine, or
a container, and one run can mix them.

```{toctree}
:maxdepth: 1
:caption: Start

demos
getting-started
examples
```

```{toctree}
:maxdepth: 1
:caption: Guides

guides/run-a-test
guides/write-phases
guides/debug-a-run
guides/nixos-tests
guides/pytest
guides/environments
guides/clusters
guides/networks
guides/other-systems
guides/agents
All tasks, by name <howto>
```

```{toctree}
:maxdepth: 1
:caption: Reference

command
python-api
library
test-options
guest-options
kind-options
kubernetes-options
run-output
backends
```

```{toctree}
:maxdepth: 1
:caption: Explanation

store-and-memory
kubernetes
architecture/index
design/runner
```

```{toctree}
:maxdepth: 1
:caption: Contributing

contributing
```

What was measured, tried or proposed, kept for contributors. Each page says
in its first lines what is built.

```{toctree}
:maxdepth: 1
:caption: Proposals and records

design/rewrite
design/console-guests
design/router-lab
design/pytest
design/dinix-guests
design/macos-guest-spike/README
```
