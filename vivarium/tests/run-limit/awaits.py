"""Wait for ever at an `await`: the run's limit ends it."""

from __future__ import annotations

import anyio
from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    del vms
    await anyio.sleep_forever()
