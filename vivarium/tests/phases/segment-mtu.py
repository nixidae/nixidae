"""Each interface has its segment's MTU, and a frame one byte over it does not leave."""

from __future__ import annotations

from vivarium_runner import Machines

NARROW = 1400
WIDE = 65000
"""`vivarium.mtu`'s default: `wide` declares nothing."""

ICMP = 28
"""IPv4 and ICMP headers: `ping -s` names the payload."""


async def test(vms: Machines) -> None:
    for vm in vms.values():
        for interface, want in (("narrow", NARROW), ("wide", WIDE)):
            mtu = (await vm.net.device(interface))["mtu"]
            if mtu != want:
                raise AssertionError(f"{vm.name}: {interface} has MTU {mtu}, want {want}")
    print(f"[test] narrow is {NARROW} and wide is {WIDE} on every guest")

    a = vms.a
    await a.net.wait_answers("10.81.1.2", 60, size=NARROW - ICMP, fragment=False)
    if await a.net.answers("10.81.1.2", size=NARROW - ICMP + 1, fragment=False):
        raise AssertionError(f"a {NARROW + 1}-byte packet left on narrow")
    print(f"[test] narrow carries {NARROW} bytes through the hub, and refuses {NARROW + 1}")

    await a.net.wait_answers("10.81.2.2", 60, size=9000 - ICMP, fragment=False)
    print("[test] wide carries 9000 bytes")
