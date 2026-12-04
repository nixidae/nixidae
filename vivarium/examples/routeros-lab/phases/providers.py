"""The providers: each BGP session between two of them is up, and each
reaches the others' networks through it.

The sessions toward the company stay down until a student configures
edge: the providers try, and edge does not answer yet.
"""

from __future__ import annotations

import ipaddress
from typing import Any

from routeros_lab import field
from vivarium_runner import Machine, Machines

CONVERGE = 90
"""The sessions start some seconds after the configuration is in."""


async def established(vm: Machine) -> set[str]:
    """The names of *vm*'s established sessions, with RouterOS's `-1` cut."""
    out = (await vm.succeed("/routing bgp session print terse")).stdout
    names: set[str] = set()
    for line in out.splitlines():
        name = field(line, "name")
        if name is not None and "E" in line.split()[:3]:
            names.add(name.removesuffix("-1"))
    return names


async def active(vm: Machine, prefix: str) -> bool:
    out = (await vm.succeed(f'/ip route print terse where dst-address="{prefix}" and active')).stdout
    return any(field(line, "dst-address") == prefix for line in out.splitlines())


async def test(vms: Machines) -> None:
    topology: dict[str, Any] = vms.settings["topology"]  # Any: Nix's JSON, shaped by topology.nix
    providers = {name: device for name, device in topology["devices"].items() if device["role"] == "provider"}
    for cable in topology["cables"].values():
        a, b = cable["a"], cable["b"]
        if a["device"] not in providers or b["device"] not in providers:
            continue
        for end in (a, b):
            vm, port = vms[end["device"]], end["port"]

            async def up(vm: Machine = vm, port: str = port) -> bool | None:
                return True if port in await established(vm) else None

            await vm.until(f"{vm.name}'s session {port} is established", up, timeout=CONVERGE)
            vm.say(f"session {port} established")

    for name in providers:
        vm = vms[name]
        for other, device in providers.items():
            if other == name:
                continue
            for address in device["networks"]:
                prefix = str(ipaddress.ip_interface(address).network)

                async def routed(vm: Machine = vm, prefix: str = prefix) -> bool | None:
                    return True if await active(vm, prefix) else None

                await vm.until(f"{name} has a route to {other}'s {prefix}", routed, timeout=CONVERGE)
        vm.say("has a route to every other provider's networks")
