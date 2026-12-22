# vivarium

NixOS integration tests, in the spirit of `nixosTest`. You describe some
guests as NixOS modules and write Python that checks them. vivarium boots
the guests, runs your checks and tears everything down. The default guest is a
[User-Mode Linux][uml] kernel, an ordinary process: it needs no `/dev/kvm` and
no root, so a test runs in a Nix build sandbox, in CI, or in a container.

`hello.nix`:

```nix
{
  vivarium ?
    (import (builtins.fetchTarball "https://github.com/nixidae/vivarium/archive/main.tar.gz") { }).lib,
}:
vivarium.mkTest {
  name = "hello";
  # Each guest is a NixOS module.
  nodes.server.vivarium.lan = { network = "lan"; address = "192.168.1.1/24"; };
  nodes.client.vivarium.lan = { network = "lan"; address = "192.168.1.2/24"; };
  phases.check = {
    script = ./check.py;
    after = [ "boot" ]; # `boot` waits until every guest is up
  };
}
```

`check.py`:

```python
from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    await vms.client.succeed("ping -c 1 server")  # guests know each other by name
```

```console
$ nix build --file hello.nix --print-build-logs             # in the sandbox, as CI runs it
$ nix run --file hello.nix driverDebug -- --out ./out       # by hand; a failure pauses with the guests up
```

- **Four backends, one test.** A guest can also be a QEMU or libkrun virtual
  machine, or a container. One run can mix them on one network.
- **You can stop a run and look inside.** Pause at a failure, send Python to
  the live guests, and try the edited test without a new boot. An agent does
  the same through an MCP server.
- **Every run leaves evidence:** a log per guest, a timing report, and each
  event as a line of JSON.
- **A test can be an environment.** `vivarium up` keeps the guests, and your
  shell and browser reach them by name.
- **Your nixos-tests still run**, through `fromNixosTest`.

vivarium needs Nix, with the `fetch-tree` feature or `flakes`, on x86_64 Linux
with user namespaces. On an Apple Silicon Mac, libkrun guests run too.

The documentation is at [nixidae.org/vivarium](https://nixidae.org/vivarium/):
start with [Getting
started](https://nixidae.org/vivarium/getting-started.html). vivarium is
developed in [nixidae](https://github.com/nixidae/nixidae), under Apache-2.0.

[uml]: https://docs.kernel.org/virt/uml/user_mode_linux_howto_v2.html
