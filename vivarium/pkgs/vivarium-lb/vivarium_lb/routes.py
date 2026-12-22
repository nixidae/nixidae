"""The router's routes this controller owns, over rtnetlink.

Its routes carry their own protocol number, so a restart finds and
replaces what an earlier run left, and never touches another's.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable, Mapping
from typing import Any, Final

from pyroute2 import AsyncIPRoute

from .model import Route

PROTOCOL: Final = 244
"""rtnetlink protocol number of the routes this controller adds. Not one
`/etc/iproute2/rt_protos` names."""


# Any: a decoded rtnetlink route message, whose attributes pyroute2 does not type.
def parse(message: Mapping[str, Any]) -> Route:
    """One IPv4 route message as a route."""
    hops = message.get("multipath") or [message]
    gateways = tuple(sorted(gateway for hop in hops if (gateway := hop.get("gateway")) is not None))
    # `get`, not `[]`: only that finds an attribute, such as `dst`, beside the header.
    return Route(ipaddress.IPv4Network((message.get("dst"), message.get("dst_len"))), gateways)


# Any: pyroute2's keywords for a route are of several types.
def next_hops(route: Route) -> dict[str, Any]:
    if len(route.gateways) == 1:
        return {"gateway": route.gateways[0]}
    return {"multipath": [{"gateway": gateway} for gateway in route.gateways]}


class Table:
    def __init__(self, table: int) -> None:
        self.table = table

    async def _current(self, netlink: AsyncIPRoute) -> set[Route]:
        dump = await netlink.route("dump", family=socket.AF_INET, table=self.table, proto=PROTOCOL)
        return {parse(message) async for message in dump}

    async def current(self) -> set[Route]:
        async with AsyncIPRoute() as netlink:
            return await self._current(netlink)

    async def converge(self, desired: Iterable[Route]) -> tuple[set[Route], set[Route]]:
        """Make the table hold *desired*; returns what it added and removed."""
        want = {Route(route.destination, tuple(sorted(route.gateways))) for route in desired}
        async with AsyncIPRoute() as netlink:
            have = await self._current(netlink)
            added, removed = want - have, have - want
            replaced = {route.destination for route in added}
            stale = {route for route in removed if route.destination not in replaced}
            for route in added:
                await netlink.route(
                    "replace", dst=str(route.destination), table=self.table, proto=PROTOCOL, **next_hops(route)
                )
            for route in stale:
                await netlink.route("del", dst=str(route.destination), table=self.table, proto=PROTOCOL)
        return added, stale
