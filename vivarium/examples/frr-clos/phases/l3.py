"""L3 over EVPN: symmetric routing between VLANs in VRF RED.

A server on VLAN 10 reaches one on VLAN 20, through its leaf's anycast
gateway and the L3 VNI. A leaf advertises a host route only once it has
heard from the host: a silent server is not routed until it speaks. The
route is in the tenant's VRF only: the underlay's own table never
carries a tenant prefix.
"""

from __future__ import annotations

from fabric import CONVERGE
from vivarium_runner import Machines, RouteInfo


async def test(vms: Machines) -> None:
    servers = vms.settings["clos"]["servers"]
    source = next(name for name, server in servers.items() if server["vlan"] == "10")
    target = next(name for name, server in servers.items() if server["vlan"] == "20")
    leaf = servers[source]["leaf"]
    address = servers[target]["address"]

    silent = await vms[leaf].net.routes(address, vrf="RED")
    if silent:
        raise AssertionError(f"{leaf} routes {target} before it said anything: {silent}")
    for name, server in servers.items():
        gateway = vms.settings["clos"]["gateways"][server["vlan"]]
        await vms[name].net.wait_answers(gateway, CONVERGE)
    print(f"[test] {leaf} had no route to {target} until each server greeted its gateway")

    await vms[source].net.wait_answers(address, CONVERGE)
    print(f"[test] {source} on VLAN 10 reaches {target} on VLAN 20, routed")

    async def routed() -> tuple[RouteInfo, ...] | None:
        return await vms[leaf].net.routes(address, vrf="RED") or None

    tenant = await vms[leaf].until(f"a route to {address} in VRF RED", routed, CONVERGE)
    underlay = [*await vms[leaf].net.routes(address), *await vms[leaf].net.routes("10.1.20.0/24")]
    if underlay:
        raise AssertionError(f"{leaf}'s main table carries a tenant route: {underlay}")
    print(f"[test] {leaf} routes {address} in VRF RED ({tenant}) and not in its main table")
