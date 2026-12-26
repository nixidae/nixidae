"""Does every guest get `defaults`, and know its peers by name?

`defaults` writes /etc/vivarium-defaults into every guest. Each guest must
resolve the other by hostname to its `vec1` address, from /etc/hosts
alone, and reach it by that name.
"""

from __future__ import annotations

from vivarium_runner import Machines

ADDRESSES = {"server": "192.168.99.2", "client": "192.168.99.3"}


async def test(vms: Machines) -> None:
    for name, vm in (("server", vms.server), ("client", vms.client)):
        if "from-defaults" not in (await vm.files.read_text("/etc/vivarium-defaults")).splitlines():
            raise AssertionError(f"{name} has no `defaults`")
        peer = "client" if name == "server" else "server"
        resolved = await vm.net.lookup(peer)
        if resolved != (ADDRESSES[peer],):
            raise AssertionError(f"{name} resolves {peer} to {resolved}, not {ADDRESSES[peer]}")
        await vm.net.ping(peer, 1, timeout=2)
        print(f"[test] {name}: defaults applied; {peer} is {resolved[0]} and answers")
