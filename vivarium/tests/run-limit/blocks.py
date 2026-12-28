"""Block the event loop for ever: only the watchdog can end the run."""

from __future__ import annotations

import threading

from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    del vms
    threading.Event().wait()
