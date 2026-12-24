"""A connection caps how many calls it answers at once, and the asking
end queues its own excess under that cap (nixidae/security#26).

Without the cap, a peer that pipelines calls and never reads the answers
grows the answering end without bound: one answer task per call, each
blocked on a send the peer does not drain.
"""

from __future__ import annotations

import contextlib
import socket
import sys
from collections.abc import AsyncIterator
from typing import Any

import anyio
import pytest
from anyio.abc import UNIXSocketStream

from huggorm.protocol import (
    ASK_WINDOW,
    IN_FLIGHT_LIMIT,
    Channel,
    Control,
    Faults,
    Op,
    Peer,
    ProtocolError,
    build_identity,
)


@pytest.fixture
async def pair() -> AsyncIterator[tuple[Channel, Channel]]:
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    left = Channel(await UNIXSocketStream.from_socket(a))
    right = Channel(await UNIXSocketStream.from_socket(b))
    try:
        yield left, right
    finally:
        await left.aclose()
        await right.aclose()


def test_the_window_sits_below_the_limit() -> None:
    """The asking end's window is under the answering end's limit, so a
    client queues its own excess instead of tripping the hard cap. The
    gap is the headroom for a cancelled ask: the asker frees its slot at
    once, the answerer's entry lives until the answer task unwinds."""
    assert 0 < ASK_WINDOW < IN_FLIGHT_LIMIT


@pytest.mark.anyio
async def test_serve_refuses_a_call_past_the_in_flight_limit(pair: tuple[Channel, Channel]) -> None:
    """An answer still in flight holds its id. Past the limit, the next
    call is a protocol error, which closes the connection."""
    left, _ = pair
    answerer = Peer(left, Faults())
    answerer._in_flight_limit = 2

    async def blocks() -> list[Any]:
        await anyio.sleep_forever()
        raise AssertionError("unreachable")

    async with anyio.create_task_group() as tg:
        answerer.serve(tg, 1, blocks)
        answerer.serve(tg, 2, blocks)
        with pytest.raises(ProtocolError, match="in flight"):
            answerer.serve(tg, 3, blocks)
        tg.cancel_scope.cancel()


@pytest.mark.anyio
async def test_a_cancelled_answer_still_counts_until_it_unwinds(pair: tuple[Channel, Channel]) -> None:
    """A CANCEL cancels the scope, but the id stays in the table until
    the task unwinds. If a cancelled answer did not count, a
    CALL+CANCEL flood would slip past the limit while its tasks drain."""
    left, _ = pair
    answerer = Peer(left, Faults())
    answerer._in_flight_limit = 2

    async def blocks() -> list[Any]:
        await anyio.sleep_forever()
        raise AssertionError("unreachable")

    async with anyio.create_task_group() as tg:
        answerer.serve(tg, 1, blocks)
        answerer.serve(tg, 2, blocks)
        # The scopes are cancelled, but nothing has checkpointed, so the
        # tasks have not unwound and both ids are still in the table.
        answerer.cancel(1)
        answerer.cancel(2)
        with pytest.raises(ProtocolError, match="in flight"):
            answerer.serve(tg, 3, blocks)
        tg.cancel_scope.cancel()


@pytest.mark.anyio
async def test_the_window_queues_an_ask_until_a_slot_frees(pair: tuple[Channel, Channel]) -> None:
    """With the window full, a further ask waits before it sends. Only
    when an answer frees a slot does the queued ask reach the wire."""
    left, right = pair
    asker = Peer(left, Faults())
    asker._window = anyio.Semaphore(1)

    async def reader() -> None:
        while True:
            asker.deliver(await left.receive())

    sent: list[int] = []

    async def one(value: int) -> None:
        await asker.ask(Op.CONTROL, Control.PING, [value])
        sent.append(value)

    with anyio.fail_after(10):
        async with anyio.create_task_group() as tg:
            tg.start_soon(reader)
            tg.start_soon(one, 1)
            tg.start_soon(one, 2)

            first = await right.receive()
            # The window holds one slot, so only the first ask is on the
            # wire; the second waits.
            with anyio.move_on_after(0.3) as scope:
                await right.receive()
                raise AssertionError("the second ask passed the window")
            assert scope.cancel_called

            await right.send([Op.RESULT, first[1], None])
            second = await right.receive()
            await right.send([Op.RESULT, second[1], None])
            tg.cancel_scope.cancel()
    assert {first[3][0], second[3][0]} == {1, 2}


@pytest.mark.skipif(
    sys.platform == "darwin",
    reason="the exact send/receive buffer sizes are Linux accounting; darwin counts them differently",
)
@pytest.mark.anyio
async def test_a_connection_caps_calls_in_flight_whole() -> None:
    """The artefact: a raw client against a real dispatcher, over a
    socketpair. The client pipelines more pings than the limit, as the
    issue measured.

    The answer direction has a tiny socket buffer, so the first answers
    fill it and their tasks block on the send, exactly as a peer that
    never reads grows the server. The client sends every ping before it
    reads one, so the in-flight count climbs: the dispatcher starts at
    most the limit of answer tasks, then the next call is a protocol
    error that STOPS the reader. No more tasks start, so the memory stops
    growing, and the server closes the stream, which ends the connection.
    Without the cap, every ping gets its own task, all are answered, and
    the connection never ends (the test times out).

    A client that never reads is let go the same way, by the stream close
    on the reader stopping, rather than pinned until the sweeper reaps the
    token; `test_connection_pin.py` proves that path (nixidae/security#69).

    The end reads as a reset, not a clean EOF: the server stopped reading
    at the cap, so its receive buffer still holds the pings past it, and a
    socket closed with unread data sends RST.
    """
    from huggorm.server import dispatching

    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    # Only the answer direction (server b -> client a) is throttled, so
    # the pings flow in but their answers pile up unsent.
    a.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
    b.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2048)
    client = Channel(await UNIXSocketStream.from_socket(a))
    server = await UNIXSocketStream.from_socket(b)
    extra = 64
    results = 0
    saw_close = False

    with anyio.fail_after(120):
        async with anyio.create_task_group() as tg, dispatching() as dispatcher:
            tg.start_soon(lambda: dispatcher.connection(server, trusted=True))

            await client.send([Op.HELLO, build_identity(), None])
            assert (await client.receive())[0] is Op.WELCOME

            # Every ping before the first read: the answers cannot drain,
            # so the in-flight count climbs to the cap. The pings fit the
            # client->server buffer, which is not throttled. The server
            # closes the connection when the cap trips, so the flood may
            # break mid-send; that disconnect is the point (#69), not a
            # failure.
            with contextlib.suppress(anyio.BrokenResourceError, anyio.ClosedResourceError):
                for cid in range(1, IN_FLIGHT_LIMIT + extra + 1):
                    await client.send([Op.CONTROL, cid, Control.PING, []])

            while True:
                try:
                    frame = await client.receive()
                except (anyio.EndOfStream, anyio.BrokenResourceError):
                    saw_close = True
                    break
                if frame[0] is Op.RESULT:
                    results += 1
            tg.cancel_scope.cancel()

    # The server closed the connection and not every ping was answered:
    # the cap cut the flood short and the reader stop disconnected the
    # peer (#69), instead of starting a task for all of them. The per-call
    # bound is proven deterministically in
    # `test_serve_refuses_a_call_past_the_in_flight_limit`.
    assert saw_close, "the server did not close the connection: the cap did not trip"
    assert results < IN_FLIGHT_LIMIT + extra, "every ping was answered: the cap did not trip"
    await client.aclose()
