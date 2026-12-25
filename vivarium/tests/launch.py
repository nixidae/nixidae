"""Instances of one template: each its own name, address and user data; a terminated one's slot comes back.

nixidae/nixidae#1408.
"""

from __future__ import annotations

from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    base = vms.base
    first = await vms.launch("worker", "w1", user_data="token-1")
    second = await vms.launch("worker", "w2", user_data="token-2")

    for vm, address, token in ((first, "10.9.0.100", "token-1"), (second, "10.9.0.101", "token-2")):
        assert (await vm.succeed("hostname")).stdout == vm.name
        # networkd applies the instance's address on its own time, after boot.
        await vm.net.wait_address(address, "eth1", timeout=30)
        assert (await vm.files.read_text("/run/vivarium/user-data")).rstrip("\n") == token
        await base.net.ping(address, 2, timeout=5)
    await first.net.ping("10.9.0.101", 2, timeout=5)
    print("[test] two instances, each with its own name, address and user data, reach each other")

    await vms.terminate("w1")
    assert "w1" not in vms
    assert not first.alive(), "w1 still runs after terminate"
    assert not await base.net.answers("10.9.0.100", timeout=2), "10.9.0.100 answers"

    third = await vms.launch("worker", "w3")
    assert third.spec.index == first.spec.index, "w3 did not take w1's free index"
    await third.net.wait_address("10.9.0.100", "eth1", timeout=30)
    assert not await third.files.exists("/run/vivarium/user-data"), "/run/vivarium/user-data is there"
    await base.net.ping("10.9.0.100", 2, timeout=5)
    print("[test] a terminated instance's index and address come back")

    for name in ("w2", "w3"):
        await vms.terminate(name)
    assert sorted(vms) == ["base"]
