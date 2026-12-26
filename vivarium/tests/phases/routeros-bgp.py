"""eBGP between RouterOS and FRR, and a path between two LANs that only
BGP built."""

from __future__ import annotations

import json

import anyio
from vivarium_runner import Machines

CONVERGE = 60


async def test(vms: Machines) -> None:
    r1, f1, a, b = vms.r1, vms.f1, vms.a, vms.b

    with anyio.fail_after(CONVERGE):
        while True:
            peers = json.loads((await f1.succeed("vtysh -c 'show bgp ipv4 unicast summary json'")).stdout)["peers"]
            routeros = (await r1.succeed("/routing bgp session print terse where remote.address=10.0.0.2")).stdout
            if peers.get("10.0.0.1", {}).get("state") == "Established" and " E " in f" {routeros} ":
                break
            await anyio.sleep(1)
    print("[test] the session is up on both ends")

    with anyio.fail_after(CONVERGE):
        while "10.2.0.0/24" not in (learned := (await r1.succeed("/ip route print terse where bgp")).stdout):
            await anyio.sleep(1)
    print(f"[test] RouterOS learned FRR's LAN: {learned.strip()}")

    routes = json.loads((await f1.succeed("vtysh -c 'show ip route 10.1.0.0/24 json'")).stdout)
    if routes.get("10.1.0.0/24", [{}])[0].get("protocol") != "bgp":
        raise AssertionError(f"FRR has no BGP route to RouterOS's LAN: {routes}")
    print("[test] FRR learned RouterOS's LAN")

    for src, dst in ((a, "10.2.0.2"), (b, "10.1.0.2")):
        pings = await src.net.ping(dst, 3, timeout=2)
        # TTL 64 from a Linux guest, less one per router.
        if pings["ttl"] != 62:
            raise AssertionError(f"{src.name} reached {dst} other than through both routers: {pings}")
    print("[test] a and b reach each other through both routers")
