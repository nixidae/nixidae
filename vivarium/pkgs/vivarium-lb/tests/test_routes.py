"""`routes.Table` against a real kernel, in a network namespace of the test's own."""

from __future__ import annotations

import ipaddress
import multiprocessing
import os
from collections.abc import Awaitable, Callable

import anyio
from pyroute2 import AsyncIPRoute
from vivarium_lb.model import Route
from vivarium_lb.routes import PROTOCOL, Table

TABLE = 77
STATIC = 4


def route(destination: str, *gateways: str) -> Route:
    return Route(ipaddress.IPv4Network(destination), gateways)


async def _lan() -> None:
    async with AsyncIPRoute() as netlink:
        await netlink.link("add", ifname="lan", kind="dummy")
        [index] = await netlink.link_lookup(ifname="lan")
        await netlink.link("set", index=index, state="up")
        await netlink.addr("add", index=index, address="10.0.2.1", prefixlen=24)


def _isolated(body: Callable[[], Awaitable[None]]) -> None:
    os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNET)

    async def run() -> None:
        await _lan()
        await body()

    anyio.run(run)


def isolated(body: Callable[[], Awaitable[None]]) -> None:
    """Run *body* as root of a new network namespace with one interface.

    A fork, not a thread: `unshare` of a user namespace needs a process
    with one thread."""
    child = multiprocessing.get_context("fork").Process(target=_isolated, args=(body,))
    child.start()
    child.join(30)
    assert child.exitcode == 0


async def _converges() -> None:
    table = Table(TABLE)
    one, two = route("10.200.0.1/32", "10.0.2.15"), route("10.200.0.2/32", "10.0.2.16", "10.0.2.15")
    pods = route("10.244.1.0/24", "10.0.2.16")
    two_sorted = route("10.200.0.2/32", "10.0.2.15", "10.0.2.16")
    assert await table.converge([one, two, pods]) == ({one, two_sorted, pods}, set())
    assert await table.current() == {one, two_sorted, pods}
    assert await table.converge([one, two, pods]) == (set(), set())

    # A new gateway replaces the route in place: added, not removed.
    moved = route("10.200.0.1/32", "10.0.2.16")
    assert await table.converge([moved, pods]) == ({moved}, {two_sorted})
    assert await table.current() == {moved, pods}


async def _leaves_others() -> None:
    async with AsyncIPRoute() as netlink:
        await netlink.route("add", dst="10.99.0.0/24", gateway="10.0.2.20", table=TABLE, proto=STATIC)
        await netlink.route("add", dst="10.98.0.0/24", gateway="10.0.2.20", table=TABLE + 1, proto=PROTOCOL)
    assert await Table(TABLE).current() == set()
    assert await Table(TABLE).converge([]) == (set(), set())
    async with AsyncIPRoute() as netlink:
        left = {message.get("dst") async for message in await netlink.route("dump", table=TABLE)}
    assert left == {"10.99.0.0"}
    assert await Table(TABLE + 1).current() == {route("10.98.0.0/24", "10.0.2.20")}


def test_the_table_holds_what_is_desired_and_nothing_older() -> None:
    isolated(_converges)


def test_another_protocols_and_another_tables_routes_stay() -> None:
    isolated(_leaves_others)
