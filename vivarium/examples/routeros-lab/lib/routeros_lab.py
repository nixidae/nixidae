"""The lab's topology as check.py's phases read it, and RouterOS output parsing.

RouterOS is a device CLI, not a shell: a command such as `/ping` exits 0
whether a reply came or not, so these read what it printed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from vivarium_runner import Machines

PASSWORD = "vivarium"
"""admin's password: vivarium sets it at the first console login."""


@dataclass(frozen=True, slots=True)
class Device:
    name: str
    role: str
    ssh: int
    winbox: int
    mgmt: str
    vlan: int | None


def devices(vms: Machines) -> list[Device]:
    """Every RouterOS device of topology.nix, by name."""
    topology: dict[str, Any] = vms.settings["topology"]  # Any: Nix's JSON, shaped by topology.nix
    mgmt: dict[str, str] = topology["management"]["addresses"]
    return [
        Device(
            name=name,
            role=device["role"],
            ssh=device["ssh"],
            winbox=device["winbox"],
            mgmt=mgmt[name],
            vlan=device.get("vlan"),
        )
        for name, device in sorted(topology["devices"].items())
    ]


def vlan_network(vms: Machines, vlan: int) -> str:
    """The first three octets of *vlan*'s network, with the dot: `192.168.10.`."""
    network: str = vms.settings["topology"]["vlans"][str(vlan)]["network"]
    return network.rpartition(".")[0] + "."


def received(out: str) -> int:
    """The `received=` count of a RouterOS `/ping` or `/tool romon ping`."""
    counts = re.findall(r"received=(\d+)", out)
    if not counts:
        raise AssertionError(f"no received count in:\n{out}")
    return int(counts[-1])


def field(line: str, name: str) -> str | None:
    """The value of *name* in one `print terse` line."""
    found = re.search(rf"(?:^|\s){re.escape(name)}=(\S+)", line)
    return found.group(1) if found else None
