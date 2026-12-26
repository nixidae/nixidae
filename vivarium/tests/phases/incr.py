#!/usr/bin/env python3
"""Does a guest's incremental write reach the host incrementally?

The streaming design rests on this. Two things could stop it and they
need different fixes, so the probe tells them apart: the guest may not
have flushed, or the host may not see a change it has already made.

Every reading compares what the guest says the file holds against what
the host reads at the same moment.
"""

from __future__ import annotations

from pathlib import Path

import anyio
from vivarium_runner import Machine, Machines

DRIP = "/artifacts/drip"


async def sizes(vm: Machine, host_path: Path) -> tuple[int, int]:
    """(what the guest sees, what the host sees), as close to together
    as two different machines allow."""
    guest = (await vm.files.stat(DRIP))["size"] if await vm.files.exists(DRIP) else 0
    try:
        host = host_path.stat().st_size
    except OSError:
        host = 0
    return guest, host


async def test(vms: Machines) -> None:
    vm = vms.one
    here = vms.artifacts / "one" / "drip"

    # In a file, not inline: systemd expands `$i` itself, so an
    # inline loop runs with every variable empty and writes nothing.
    # A bash `echo` is one write(2) per line -- no userspace buffer
    # stands between it and the kernel.
    await vm.files.write_text("/tmp/drip.sh", "for i in 1 2 3 4 5 6; do echo line-$i; sleep 1; done\n")
    await vm.units.run("drip", ["bash", "/tmp/drip.sh"], output=DRIP)

    readings = []
    for _ in range(10):
        await anyio.sleep(0.6)
        readings.append(await sizes(vm, here))
    print(f"[test] (guest, host) bytes: {readings}")

    print(f"[test] the writer unit ended as: {await vm.units.state('drip')}")
    print("\n".join((await vm.units.messages("drip"))[-5:]))

    final = await sizes(vm, here)
    print(f"[test] after it finished: guest {final[0]}, host {final[1]}")

    # Does asking the guest to sync change what the host sees?
    await vm.succeed("sync")
    after_sync = await sizes(vm, here)
    print(f"[test] after sync: guest {after_sync[0]}, host {after_sync[1]}")
