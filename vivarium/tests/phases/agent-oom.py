"""A command the kernel kills for memory fails, and the agent answers the next one."""

from __future__ import annotations

from vivarium_runner import Machines

SIGKILL = -9
"""The agent's status for a command killed by signal 9: the shell execs it."""


async def test(vms: Machines) -> None:
    a = vms.a
    # `tail` holds the whole of a line in memory, and /dev/zero has no newline.
    done = await a.execute("tail /dev/zero", timeout=120)
    if done.returncode != SIGKILL:
        raise AssertionError(f"tail /dev/zero ended with {done.returncode}, not the OOM killer's SIGKILL")
    kernel = (await a.succeed("dmesg")).stdout
    killed = [line for line in kernel.splitlines() if "Out of memory: Killed process" in line]
    if not killed or not all("(tail)" in line for line in killed):
        raise AssertionError(f"the kernel did not kill tail alone: {killed}")
    if (state := await a.units.state("vivarium-agent")) != "active":
        raise AssertionError(f"the agent's unit is {state}")
    print("[test] the OOM killer ends the command, and the agent runs the next one")
