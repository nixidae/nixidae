"""The cables: each dataplane port sees the neighbour topology.nix names,
and takes no MTU above the cable's.

RouterOS's neighbour discovery (MNDP, LLDP) runs on every port with no
address and no configuration, so a fresh lab already shows its own
cabling. A student's first map of the lab comes from the same command.
"""

from __future__ import annotations

from typing import Any

from routeros_lab import field
from vivarium_runner import Machine, Machines

DISCOVERY = 120
"""Neighbour discovery announces every 30 s; a few rounds settle it."""


async def neighbours(vm: Machine) -> dict[str, set[str]]:
    """The identities *vm* sees, by its own port."""
    out = (await vm.succeed("/ip neighbor print terse")).stdout
    seen: dict[str, set[str]] = {}
    for line in out.splitlines():
        port, identity = field(line, "interface"), field(line, "identity")
        if port is not None and identity is not None:
            seen.setdefault(port, set()).add(identity)
    return seen


async def test(vms: Machines) -> None:
    topology: dict[str, Any] = vms.settings["topology"]  # Any: Nix's JSON, shaped by topology.nix
    # Each end of a cable between two devices; the gateway runs no discovery.
    ends = [
        (end["device"], end["port"], other["device"])
        for cable in topology["cables"].values()
        for end, other in ((cable["a"], cable["b"]), (cable["b"], cable["a"]))
        if end["device"] in topology["devices"] and other["device"] in topology["devices"]
    ]
    for device, port, peer in ends:
        vm = vms[device]

        async def sees(vm: Machine = vm, port: str = port, peer: str = peer) -> bool | None:
            return True if peer in (await neighbours(vm)).get(port, set()) else None

        await vm.until(f"{device} sees {peer} on {port}", sees, timeout=DISCOVERY)
        vm.say(f"sees {peer} on {port}")

    # Measured: with vivarium's default host_mtu (65000) every port takes
    # mtu=9000; with the cable's mtu, RouterOS answers "could not set mtu".
    limit = topology["mtu"]
    for device, port, _ in ends:
        refused = await vms[device].execute(f"/interface ethernet set {port} mtu={limit + 1}")
        if refused.returncode == 0:
            raise AssertionError(f"{device}'s {port} took an MTU of {limit + 1}: the cable is not locked at {limit}")
    vms[ends[0][0]].say(f"no dataplane port takes an MTU above {limit}")
