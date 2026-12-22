"""vivarium-krun-exit-on-stop SET_KRUN_EXIT MOUNT POWEROFF REBOOT: tell libkrun why the guest stops.

Runs as the guest goes down, and systemd's queue says which way: a reboot
has a job for `reboot.target`.
"""

from __future__ import annotations

import os
import sys

import anyio
from vivarium_agent import systemd


async def rebooting() -> bool:
    async with systemd.connect() as manager:
        return "reboot.target" in await manager.jobs()


def main(argv: list[str]) -> None:
    program, mount, poweroff, reboot = argv
    os.execv(program, [program, mount, reboot if anyio.run(rebooting) else poweroff])


if __name__ == "__main__":
    main(sys.argv[1:])
