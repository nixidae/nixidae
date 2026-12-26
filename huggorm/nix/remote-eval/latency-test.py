"""What each step of a warm-server session costs at the link the test
declares (nixidae/nixidae#738).

The same session runs over both ways in: sshd forwarding to the
server's socket, and the server's own SSH listener.
Each keeps one SSH link: open it, connect, acquire, mount, a cold
evaluation, the same evaluation warm, two passes that run their reads
again, a second state shown the tree's shape, an edit of one file
shown to it, then a new connection over the same link that claims the
state.
Each step reports its seconds and its callbacks.
"""

from __future__ import annotations

import json
from typing import Any

from vivarium_runner import Machines

ROOT = "/root/warm"
KEY = "/root/.ssh/id_ed25519"
VIAS = ("socket", "listen")


async def test(vms: Machines) -> None:
    client = vms.client
    settings: dict[str, Any] = vms.settings  # Any: vivarium's settings, read by key.
    if not await client.files.exists(ROOT):
        await client.files.copy(settings["project"], ROOT)
        await client.files.write_text(f"{ROOT}/live.txt", "warm\n")

    rows = []
    for via in VIAS:
        result = await client.succeed(
            f"{settings['python']} {settings['warm']} sweep --server {settings['server']}"
            f" --socket {settings['socket']} --key {KEY} --root {ROOT}"
            f" --via {via} --listen-port {settings['listenPort']}",
            timeout=600,
        )
        steps: dict[str, Any] = json.loads(result.stdout)["steps"]  # Any: Timed as JSON.
        # A state shown the tree's shape asks the client only for the
        # bytes of the one edited file.
        if steps["edit"]["callbacks"] != 1:
            raise AssertionError(f"{via}: an edit of one file made {steps['edit']['callbacks']} callbacks, want 1")
        cells = "  ".join(f"{name} {s['seconds']:6.3f}s/{s['callbacks']:>2}" for name, s in steps.items())
        rows.append(f"{settings['linkName']}  {via:<6}  {cells}")
    print("[test] link  via  step seconds/callbacks\n" + "\n".join(rows))
