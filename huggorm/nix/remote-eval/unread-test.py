"""The server lets go of a peer that never reads (nixidae/security#26, nixidae/security#69).

Over SSH on a real link: the peer keeps the connection alive and answers
no channel close, so nothing but the server ends the connection.
"""

from __future__ import annotations

import json
from typing import Any

from vivarium_runner import Machine, Machines

KEY = "/root/.ssh/unread"
# Longer than the server takes to unwind a full table of answers, and
# only a pinned connection waits it out.
WAIT = 60


async def unread(client: Machine, settings: dict[str, Any], *extra: str) -> dict[str, Any]:
    # Any: the settings and the peer's JSON report.
    result = await client.succeed(
        " ".join(
            [
                settings["python"],
                settings["unread"],
                f"--server {settings['server']} --port {settings['listenPort']} --key {KEY} --wait {WAIT}",
                *extra,
            ]
        ),
        timeout=WAIT + 60,
    )
    report: dict[str, Any] = json.loads(result.stdout)
    return report


async def connections(server: Machine, port: int) -> int:
    result = await server.succeed(f"ss --no-header --numeric --tcp state established '( sport = :{port} )'")
    return len(result.stdout.splitlines())


async def test(vms: Machines) -> None:
    server, client = vms.server, vms.client
    settings = vms.settings
    port = settings["listenPort"]

    await client.succeed(f"mkdir -p /root/.ssh && ssh-keygen -q -t ed25519 -N '' -f {KEY}")
    public = (await client.succeed(f"cat {KEY}.pub")).stdout.strip()
    await server.succeed(f"mkdir -p /root/.ssh && echo '{public}' >> /root/.ssh/authorized_keys")
    await server.net.wait_listening(port)
    before = await server.units.main_pid("huggorm-server.service")

    pinned = []
    for case, arguments in {
        # Its input stays open: only the cap on calls in flight stops the reader.
        "a peer past the cap on calls in flight": "--calls 20000",
        # Under the cap: the reader stops at the end of the input.
        "a peer that half-closed": "--calls 5000 --half-close",
    }.items():
        report = await unread(client, settings, arguments)
        held = await connections(server, port)
        print(f"[test] {case}: {json.dumps(report)}, connections left on the server: {held}")
        if not report["ended"]:
            pinned.append(case)
        elif held:
            pinned.append(f"{case} (its socket is still open on the server)")
    if pinned:
        raise AssertionError(f"the server kept the connection of: {'; '.join(pinned)}")

    if await server.units.main_pid("huggorm-server.service") != before:
        raise AssertionError("the server restarted")
