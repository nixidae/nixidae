"""One key that opens more connections than it may hold (nixidae/security#70).

Opens SESSIONS SSH sessions to a huggorm server, over LINKS SSH
connections, and says HELLO on each. Prints one JSON document: how many the
server welcomed, how many it refused, and what a refusal says. With
--stranger, a second key then opens one session, while the first holds all
of its own.
"""

from __future__ import annotations

import argparse
import contextlib
import json
from collections.abc import AsyncIterator

import anyio
import asyncssh

from huggorm.protocol import Channel, Op, build_identity
from huggorm.ssh import SshStream


async def welcomed(link: asyncssh.SSHClientConnection) -> str | None:
    """Open one session and leave it open: None once welcomed, or the refusal."""
    try:
        process = await link.create_process(encoding=None)
    except asyncssh.ChannelOpenError as refusal:
        return refusal.reason
    channel = Channel(SshStream(process.stdout, process.stdin))
    await channel.send([Op.HELLO, build_identity(), None])
    answer = await channel.receive()
    if answer[0] is not Op.WELCOME:
        raise RuntimeError(f"the server answered {answer!r:.200}")
    return None


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--stranger", required=True)
    parser.add_argument("--links", type=int, required=True)
    parser.add_argument("--sessions", type=int, required=True)
    args = parser.parse_args()

    @contextlib.asynccontextmanager
    async def link(key: str) -> AsyncIterator[asyncssh.SSHClientConnection]:
        async with asyncssh.connect(
            args.server, port=args.port, username="root", client_keys=[key], known_hosts=None
        ) as connection:
            yield connection
            connection.abort()

    async with contextlib.AsyncExitStack() as stack:
        links = [await stack.enter_async_context(link(args.key)) for _ in range(args.links)]
        answers = [await welcomed(links[n % len(links)]) for n in range(args.sessions)]
        refusals = [answer for answer in answers if answer is not None]
        other = await welcomed(await stack.enter_async_context(link(args.stranger)))
        print(
            json.dumps(
                {
                    "welcomed": len(answers) - len(refusals),
                    "refused": len(refusals),
                    "says": sorted(set(refusals)),
                    "stranger": other,
                }
            )
        )


if __name__ == "__main__":
    anyio.run(main)
