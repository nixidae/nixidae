"""A connection is let go once its reader stops, even when the peer never
reads the answers (nixidae/security#69, follow-up to #26).

When the reader stops -- the peer half-closes, the in-flight cap trips, or
the server shuts down -- the answer tasks already queued are blocked inside
``Channel.send``, whose send lock and write are shielded. ``_serve`` closes
the stream before its task group waits, so those shielded sends fail fast
and the connection ends at once, instead of pinning its slot and fd until
the peer reads, hangs up, or the sweeper reaps the token.

Each test throttles only the answer direction (server -> client) with a
tiny socket buffer, so the first answers fill it and the rest block on the
send, exactly as a peer that never reads grows the server. The reader runs
inside a live ``dispatching()`` block; a ``done`` event records when the
connection lets go. Without the fix the event never sets, and the test
proves the pin as an assertion failure (then closes the client, which
releases the shielded sends so the run tears down cleanly).
"""

from __future__ import annotations

import contextlib
import socket
import sys
from collections.abc import Awaitable, Callable

import anyio
import pytest
from anyio.abc import TaskGroup, UNIXSocketStream

from huggorm.protocol import IN_FLIGHT_LIMIT, Channel, Control, Op, build_identity
from huggorm.server import dispatching

pytestmark = pytest.mark.skipif(
    sys.platform == "darwin",
    reason="the exact send/receive buffer sizes are Linux accounting; darwin counts them differently",
)

Prime = Callable[[Channel, TaskGroup], Awaitable[None]]


async def _throttled_pair() -> tuple[Channel, UNIXSocketStream]:
    """A socketpair whose answer direction (server -> client) holds a tiny
    buffer, so queued answers block on the send."""
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    a.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
    b.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2048)
    client = Channel(await UNIXSocketStream.from_socket(a))
    server = await UNIXSocketStream.from_socket(b)
    return client, server


async def _handshake(client: Channel) -> None:
    await client.send([Op.HELLO, build_identity(), None])
    welcome = await client.receive()
    assert welcome[0] is Op.WELCOME


async def _fill(client: Channel, count: int) -> None:
    """Pipeline *count* pings, tolerating the stream closing mid-send once
    the server stops reading."""
    with contextlib.suppress(anyio.BrokenResourceError, anyio.ClosedResourceError):
        for cid in range(1, count + 1):
            await client.send([Op.CONTROL, cid, Control.PING, []])


async def _is_pinned(prime: Prime, *, shutdown: bool, grace: float = 10.0) -> bool:
    """Serve one throttled connection, prime it so answers queue on a peer
    that never reads, and return whether the connection stays pinned past
    *grace* once its reader stops. *shutdown* cancels the serving scope,
    for the server-shutdown path; otherwise the reader stops on its own (a
    half-close or the cap trip)."""
    client, server = await _throttled_pair()
    done = anyio.Event()
    pinned = True
    try:
        async with dispatching() as dispatcher, anyio.create_task_group() as tg:
            serve_scope = anyio.CancelScope()

            async def serve_one() -> None:
                try:
                    with serve_scope:
                        await dispatcher.connection(server, trusted=True)
                finally:
                    done.set()

            tg.start_soon(serve_one)
            await _handshake(client)
            await prime(client, tg)
            if shutdown:
                serve_scope.cancel()

            with anyio.move_on_after(grace) as scope:
                await done.wait()
            pinned = scope.cancel_called

            # Release any pin so the group tears down: closing the client
            # fails the shielded sends the serving scope's cancel cannot.
            await client.aclose()
            with anyio.move_on_after(grace):
                await done.wait()
            serve_scope.cancel()
    finally:
        with contextlib.suppress(Exception):
            await client.aclose()
    return pinned


@pytest.mark.anyio
async def test_a_half_closed_peer_does_not_pin_the_connection() -> None:
    """Fewer calls than the cap, then a half-close and no read. The reader
    sees EOF and the connection must end, though its answers are queued on
    a direction the peer never drains. This is the pin without the flood."""

    async def prime(client: Channel, tg: TaskGroup) -> None:
        for cid in range(1, 201):
            await client.send([Op.CONTROL, cid, Control.PING, []])
        await client.stream.send_eof()

    assert not await _is_pinned(prime, shutdown=False), "a half-closed peer pinned the connection"


@pytest.mark.anyio
async def test_a_shutdown_lets_go_of_queued_answers() -> None:
    """The serving scope is cancelled while answers are queued on an unread
    peer. The connection must still end: closing the stream frees the
    shielded sends that the cancel alone cannot reach. This is the shutdown
    path #26 left open."""

    async def prime(client: Channel, tg: TaskGroup) -> None:
        tg.start_soon(_fill, client, 800)
        # Wait until every task is blocked: the filler on a full send
        # buffer, and the server's answer tasks on their shielded sends,
        # which the peer never drains. Only then is the pin set up, so the
        # coming cancel exercises the shutdown path, not a clean reader.
        await anyio.wait_all_tasks_blocked()

    assert not await _is_pinned(prime, shutdown=True), "a shutdown pinned the connection on its queued answers"


@pytest.mark.anyio
async def test_a_flood_past_the_cap_lets_the_connection_go() -> None:
    """The flood of #26: more pings than the cap, never read. The cap trips,
    the reader stops, and the close lets the connection end instead of
    pinning it until the peer hangs up or the sweeper reaps the token. This
    is the regression test for the cap-trip disconnect.

    The grace is wide because unwinding the full in-flight cap of shielded
    sends after the stream close is serial through the one send lock and
    takes a few seconds under load; a green run returns in about that, only
    a true pin waits the whole grace."""

    async def prime(client: Channel, tg: TaskGroup) -> None:
        tg.start_soon(_fill, client, IN_FLIGHT_LIMIT + 64)

    assert not await _is_pinned(prime, shutdown=False, grace=60.0), "a flood past the cap pinned the connection"
