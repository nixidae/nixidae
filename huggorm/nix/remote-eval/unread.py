"""A peer that never reads its answers (nixidae/security#26, nixidae/security#69).

Opens one SSH session to a huggorm server, reads the WELCOME, stops
reading and sends CALLS pings. It answers the server's keepalives and
never answers a channel close, so only the server can end the
connection. Prints one JSON document: whether the connection ended
within WAIT seconds, and after how long.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import time

import anyio
import asyncssh
from asyncssh.constants import MSG_CHANNEL_CLOSE

from huggorm.protocol import Channel, Control, Op, build_identity
from huggorm.ssh import SshStream

# Small, so the server's answers wait in the server after a few frames.
WINDOW = 2048


class Silent(asyncssh.SSHClientChannel[bytes]):
    """A channel that drops the server's close instead of answering it."""

    def _drop(self, _kind: int, _packet_id: int, packet: asyncssh.packet.SSHPacket) -> None:
        packet.get_remaining_payload()

    _packet_handlers = {**asyncssh.SSHClientChannel._packet_handlers, MSG_CHANNEL_CLOSE: _drop}


async def flood(channel: Channel, calls: int, *, half_close: bool) -> None:
    # The server stops reading or ends the connection while this sends.
    with contextlib.suppress(anyio.BrokenResourceError, anyio.ClosedResourceError, asyncssh.Error, OSError):
        for cid in range(1, calls + 1):
            await channel.send([Op.CONTROL, cid, Control.PING, []])
        if half_close:
            await channel.stream.send_eof()


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--calls", type=int, required=True)
    parser.add_argument("--half-close", action="store_true")
    parser.add_argument("--wait", type=float, required=True)
    args = parser.parse_args()

    asyncssh.connection.SSHClientChannel = Silent  # type: ignore[attr-defined, misc]  # asyncssh takes no channel class
    async with asyncssh.connect(
        args.server, port=args.port, username="root", client_keys=[args.key], known_hosts=None
    ) as connection:
        process = await connection.create_process(encoding=None, window=WINDOW)
        channel = Channel(SshStream(process.stdout, process.stdin))
        await channel.send([Op.HELLO, build_identity(), None])
        welcome = await channel.receive()
        if welcome[0] is not Op.WELCOME:
            raise RuntimeError(f"the server did not welcome this peer: {welcome!r}")
        process.channel.pause_reading()

        started = time.monotonic()
        async with anyio.create_task_group() as tg:

            async def send() -> None:
                await flood(channel, args.calls, half_close=args.half_close)

            tg.start_soon(send)
            with anyio.move_on_after(args.wait) as waited:
                await connection.wait_closed()
            print(json.dumps({"ended": not waited.cancel_called, "seconds": time.monotonic() - started}))
            connection.abort()
            tg.cancel_scope.cancel()


if __name__ == "__main__":
    anyio.run(main)
