"""One key may not hold every connection of the server (nixidae/security#70).

Over SSH on a real link: a key that opens more sessions than the limit, over
several SSH connections, gets the limit and no more. Another key still gets
in, and the first gets in again once it lets go.
"""

from __future__ import annotations

import json
from typing import Any

from vivarium_runner import Machines

KEYS = ("/root/.ssh/crowd", "/root/.ssh/stranger")
EXTRA = 5


async def test(vms: Machines) -> None:
    server, client = vms.server, vms.client
    settings = vms.settings
    port, limit = settings["listenPort"], settings["connectionLimit"]

    for key in KEYS:
        await client.succeed(f"mkdir -p /root/.ssh && ssh-keygen -q -t ed25519 -N '' -f {key}")
        await server.files.make_directory("/root/.ssh", mode=0o700)
        await server.files.append_text("/root/.ssh/authorized_keys", await client.files.read_text(f"{key}.pub"))
    await server.net.wait_listening(port)

    async def crowd(sessions: int) -> dict[str, Any]:
        # Any: the peer's JSON report.
        result = await client.succeed(
            f"{settings['python']} {settings['crowd']} --server {settings['server']} --port {port}"
            f" --key {KEYS[0]} --stranger {KEYS[1]} --links 3 --sessions {sessions}",
            timeout=120,
        )
        report: dict[str, Any] = json.loads(result.stdout)
        print(f"[test] {sessions} sessions of one key: {json.dumps(report)}")
        return report

    # Twice: the server gives back what the first round held.
    for _ in range(2):
        report = await crowd(limit + EXTRA)
        if (report["welcomed"], report["refused"]) != (limit, EXTRA):
            raise AssertionError(f"one key holds {report['welcomed']} connections; its limit is {limit}")
        if report["stranger"] is not None:
            raise AssertionError(f"another key was refused: {report['stranger']}")
