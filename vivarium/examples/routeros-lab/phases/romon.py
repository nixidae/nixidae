"""RoMON: edge reaches every other device of the company at layer 2, on
either path. The providers run no RoMON.

First over the management bridge, where every device is one hop away.
Then over the dataplane alone, with RoMON forbidden on every ether1:
the devices are two hops away, through switch. RoMON takes some seconds
to find a new path (measured: none at once, all after 20 s), so each
reach is waited for. The phase gives ether1 back to RoMON at the end.
"""

from __future__ import annotations

from dataclasses import dataclass

import anyio
from routeros_lab import Device, devices, received
from vivarium_runner import Machine, Machines

CONVERGE = 90


def company(vms: Machines) -> list[Device]:
    """The devices that run RoMON: all but the providers."""
    return [device for device in devices(vms) if device.role != "provider"]


@dataclass(frozen=True, slots=True)
class Neighbour:
    ident: str
    hops: int
    via: str


async def romon_id(vm: Machine) -> str:
    out = (await vm.succeed("/tool romon print")).stdout
    for line in out.splitlines():
        name, _, value = line.strip().partition(":")
        if name == "current-id":
            return value.strip()
    raise AssertionError(f"{vm.name}: no RoMON id in:\n{out}")


def discovered(out: str) -> dict[str, Neighbour]:
    """The last table `/tool romon discover` printed, by identity.

    A row: flag, address, cost, hops, the path's first hop, L2 MTU,
    identity. The table prints again each second; the last one holds.
    """
    table: dict[str, Neighbour] = {}
    for line in out.splitlines():
        words = line.split()
        if line.startswith("Flags:"):
            table = {}
        elif len(words) >= 7 and words[0] == "A" and words[3].isdigit():
            table[words[6]] = Neighbour(ident=words[1], hops=int(words[3]), via=words[4])
    return table


async def reaches(edge: Machine, ident: str) -> bool | None:
    return True if received((await edge.succeed(f"/tool romon ping id={ident} count=3")).stdout) > 0 else None


async def path(vms: Machines, hops: int, via: str | None) -> None:
    """edge reaches every device over RoMON, each *hops* away through *via*."""
    edge = vms["edge"]
    others = {device.name: await romon_id(vms[device.name]) for device in company(vms) if device.name != "edge"}
    for name, ident in others.items():
        await edge.until(f"edge reaches {name} over RoMON", lambda ident=ident: reaches(edge, ident), timeout=CONVERGE)
    table = discovered((await edge.succeed("/tool romon discover duration=5", timeout=30)).stdout)
    for name, ident in others.items():
        found = table.get(name)
        if found is None or found.ident != ident:
            raise AssertionError(f"edge's RoMON discover does not list {name} ({ident}): {table}")
        if name == via:
            continue
        if found.hops != hops or (via is not None and found.via != others[via]):
            raise AssertionError(f"edge reaches {name} by {found}, not {hops} hops through {via}")
    edge.say("reaches over RoMON: " + ", ".join(f"{name} in {table[name].hops}" for name in others))


async def forbid_ether1(vms: Machines, forbid: bool) -> None:
    command = (
        "/tool romon port add interface=ether1 forbid=yes"
        if forbid
        else "/tool romon port remove [find interface=ether1]"
    )

    async def one(vm: Machine) -> None:
        await vm.succeed(command)

    async with anyio.create_task_group() as group:
        for device in company(vms):
            group.start_soon(one, vms[device.name])


async def test(vms: Machines) -> None:
    await path(vms, hops=1, via=None)
    vms["edge"].say("RoMON over the management bridge: every device in one hop")
    await forbid_ether1(vms, forbid=True)
    try:
        await path(vms, hops=2, via="switch")
        vms["edge"].say("RoMON over the dataplane alone: each device in two hops, through switch")
    finally:
        with anyio.CancelScope(shield=True), anyio.move_on_after(60):
            await forbid_ether1(vms, forbid=False)
