"""A store call sends its caller's trace context to a daemon that asks (nixidae/nixidae#1664).

Under the `open-telemetry` feature, a client writes a W3C `traceparent`
after the handshake and after each op code (`daemon.cc:1175` and `:1225`
of Determinate v3.24.0). The daemon here speaks just enough of the
protocol to record what each `IsValidPath` carried.
"""

from __future__ import annotations

import contextvars
import functools
import pathlib

import anyio
from anyio.abc import SocketStream
from anyio.streams.buffered import BufferedByteReceiveStream

from huggorm_bindings import StorePath
from huggorm_generated import AsyncStore
from huggorm_generated._runtime import set_traceparent_source

WORKER_MAGIC_1 = 0x6E697863
WORKER_MAGIC_2 = 0x6478696F
STDERR_LAST = 0x616C7473
IS_VALID_PATH = 1
SET_OPTIONS = 19
# `SetOptions`' fixed fields before its overrides (`RemoteStore::setOptions`).
SET_OPTIONS_FIELDS = 12
PROTOCOL = 1 << 8 | 38
OPEN_TELEMETRY = "open-telemetry"

PARENTS = (
    "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01",
    "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
)


def _name(n: int) -> str:
    return f"{str(n) * 32}-traced"


class _Wire:
    def __init__(self, stream: SocketStream) -> None:
        self._stream = stream
        self._buffer = BufferedByteReceiveStream(stream)

    async def u64(self) -> int:
        return int.from_bytes(await self._buffer.receive_exactly(8), "little")

    async def string(self) -> str:
        size = await self.u64()
        data = await self._buffer.receive_exactly(size + (-size % 8))
        return data[:size].decode()

    async def strings(self) -> list[str]:
        return [await self.string() for _ in range(await self.u64())]

    async def send(self, *items: int | str | list[str]) -> None:
        out = bytearray()
        for item in items:
            if isinstance(item, int):
                out += item.to_bytes(8, "little")
            elif isinstance(item, str):
                data = item.encode()
                out += len(data).to_bytes(8, "little") + data + bytes(-len(data) % 8)
            else:
                out += len(item).to_bytes(8, "little")
                for s in item:
                    data = s.encode()
                    out += len(data).to_bytes(8, "little") + data + bytes(-len(data) % 8)
        await self._stream.send(bytes(out))


async def _daemon(features: list[str], seen: dict[str, str], stream: SocketStream) -> None:
    """One connection: the handshake, then `SetOptions` and `IsValidPath` until the client hangs up."""
    async with stream:
        wire = _Wire(stream)
        assert await wire.u64() == WORKER_MAGIC_1
        await wire.send(WORKER_MAGIC_2, PROTOCOL)
        await wire.u64()  # the client's version
        await wire.strings()  # the client's features
        await wire.send(features)
        if OPEN_TELEMETRY in features:
            seen["handshake"] = await wire.string()
        assert await wire.u64() == 0  # no CPU affinity
        await wire.u64()  # reserveSpace
        await wire.send("fake", 1, STDERR_LAST)  # version, trusted, no log
        while True:
            try:
                op = await wire.u64()
            except anyio.EndOfStream, anyio.BrokenResourceError:
                return
            traceparent = await wire.string() if OPEN_TELEMETRY in features else "absent"
            if op == SET_OPTIONS:
                for _ in range(SET_OPTIONS_FIELDS):
                    await wire.u64()
                for _ in range(2 * await wire.u64()):
                    await wire.string()
                await wire.send(STDERR_LAST)
                continue
            assert op == IS_VALID_PATH
            seen[await wire.string()] = traceparent
            await wire.send(STDERR_LAST, 0)


async def _calls(socket: pathlib.Path) -> None:
    """Two concurrent calls under two spans, then one under none."""
    current: contextvars.ContextVar[str] = contextvars.ContextVar("traceparent", default="")
    store = AsyncStore(f"unix://{socket}")

    async def under(n: int) -> None:
        current.set(PARENTS[n])
        assert not await store.is_valid_path(StorePath(_name(n)))

    previous = set_traceparent_source(current.get)
    try:
        async with anyio.create_task_group() as tg:
            for n in range(len(PARENTS)):
                tg.start_soon(under, n)
        assert not await store.is_valid_path(StorePath(_name(2)))
    finally:
        set_traceparent_source(previous)


async def _serve(features: list[str], tmp_path: pathlib.Path) -> dict[str, str]:
    seen: dict[str, str] = {}
    socket = tmp_path / "daemon.sock"
    with anyio.fail_after(30):
        async with await anyio.create_unix_listener(socket) as listener, anyio.create_task_group() as tg:
            # `None` is `serve`'s own default: `start_soon` types every positional parameter.
            tg.start_soon(listener.serve, functools.partial(_daemon, features, seen), None)
            await _calls(socket)
            tg.cancel_scope.cancel()
    return seen


async def test_each_call_sends_its_callers_traceparent(tmp_path: pathlib.Path) -> None:
    seen = await _serve([OPEN_TELEMETRY], tmp_path)

    by_path = {path.rsplit("/", 1)[1]: tp for path, tp in seen.items() if path != "handshake"}
    assert by_path == {_name(0): PARENTS[0], _name(1): PARENTS[1], _name(2): ""}


async def test_a_daemon_without_the_feature_reads_no_traceparent(tmp_path: pathlib.Path) -> None:
    seen = await _serve([], tmp_path)

    assert "handshake" not in seen
    assert set(seen.values()) == {"absent"}
    assert len(seen) == 3
