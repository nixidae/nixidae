"""The underlay: eBGP unnumbered over IPv6 link-local, IPv4 loopbacks.

Every switch's loopback reaches every other, sourced from its own, but
for spine to spine: the spines share one ASN, so each refuses the
other's loopback as an AS-path loop, as the reference design intends. A
leaf reaches the other leaf over both spines at once. No switch takes a
default route from a fabric peer's router advertisements.
"""

from __future__ import annotations

from fabric import CONVERGE, bgp_down, bgp_up, loopbacks, spread, switches
from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    fabric = switches(vms)
    await vms.until("BGP established, IPv4 and EVPN", bgp_up, CONVERGE, machines=fabric, evidence=bgp_down)
    print(f"[test] BGP established on {', '.join(fabric)}, IPv4 and EVPN")

    addresses = loopbacks(vms)
    spines = set(vms.settings["clos"]["spines"])
    for name, vm in fabric.items():
        for other, address in addresses.items():
            if other != name and not {name, other} <= spines:
                await vm.net.wait_answers(address, CONVERGE, device=addresses[name])
    print("[test] every loopback reaches every other, spine to spine aside")

    leaves = list(vms.settings["clos"]["leaves"])
    first, last = leaves[0], leaves[-1]
    await spread(vms[first], addresses[last], len(spines))
    print(f"[test] {first} reaches {last} over {len(spines)} spines at once")

    for name, vm in fabric.items():
        defaults = [*await vm.net.routes("default", family=6), *await vm.net.routes("default", family=4)]
        stray = [route for route in defaults if any(hop["device"] != "vec0" for hop in route["nexthops"])]
        if stray:
            raise AssertionError(f"{name} took a default route from the fabric: {stray}")
    print("[test] no switch routes its default through the fabric")
