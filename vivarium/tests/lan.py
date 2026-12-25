#!/usr/bin/env python3
"""Two guests, one Ethernet segment.

Checks the things everything else is built on: that guests boot, that the
host can talk to each of them over the serial line, that frames get
between them on vec1, and that each uplink is the one vivarium promises,
`uplink_ip`/24 via 10.0.2.2, in a build sandbox too. `lan-router` runs
it with the guests behind a router, where each has its own address.
"""

from __future__ import annotations

from vivarium_runner import GuestTimeout, Machines

GATEWAY = "10.0.2.2"


async def test(vms: Machines) -> None:
    server, client = vms.server, vms.client

    for vm in (server, client):
        assert (await vm.succeed("hostname")).stdout == vm.name
        print(f"[test] {vm.name} vec1: {[one['address'] for one in await vm.net.addresses('vec1', family=4)]}")

    for vm in (server, client):
        await vm.net.wait_address(str(vm.uplink_ip), "vec0", timeout=60)
        held = [(one["address"], one["prefix"]) for one in await vm.net.addresses("vec0", family=4)]
        assert held == [(vm.uplink_ip, 24)], f"{vm.name}: vec0 has {held}"
        routes = await vm.net.routes("default")
        gateways = [hop["gateway"] for route in routes for hop in route["nexthops"]]
        assert GATEWAY in gateways, f"{vm.name}: default is {routes}"
        print(f"[test] {vm.name} uplink: {vm.uplink_ip}/24 via {GATEWAY}")

    assert server.ip and client.ip, "a guest has no address on the segment"
    await server.net.ping(client.ip, 2)
    await client.net.ping(server.ip, 2)
    print("[test] both directions ping")

    try:
        await server.execute("sleep 60 >/dev/null 2>&1 & echo $!; exec sleep 60 >/dev/null", timeout=1)
    except GuestTimeout as error:
        child = int(str(error).rpartition("\n")[2])
    else:
        raise AssertionError("a command past its timeout returned")
    if child in {p["pid"] for p in await server.processes()}:
        raise AssertionError(f"pid {child} outlived the command that timed out")
    print("[test] a command past its timeout raises GuestTimeout, and its child is gone")

    await server.units.wait("sshd.service")
    failed = [unit["name"] for unit in await server.units.find() if unit["active"] == "failed"]
    print(f"[test] failed units on {server.name}: {failed or 'none'}")
