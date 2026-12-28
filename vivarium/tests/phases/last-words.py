"""Let a unit of each guest log lines while the guest powers itself off, two seconds after its stop began."""

from __future__ import annotations

import shlex

import anyio
from vivarium_runner import Machine, Machines

SCRIPT = "sleep 2; i=0; while [ $i -lt 50 ]; do echo last-$i; i=$((i+1)); done"


async def powers_off(vm: Machine) -> None:
    # A file: an old systemd-run quotes a `$` in a property once more.
    await vm.succeed(f"echo {shlex.quote(SCRIPT)} > /run/last-words")
    await vm.succeed(
        "systemd-run --unit=last-words --setenv=PATH=$PATH"
        " --property='ExecStop=/bin/sh /run/last-words' /bin/sh -c 'sleep infinity'"
    )
    # A second later, or the agent stops before it has answered.
    await vm.succeed("systemd-run --on-active=1 --timer-property=AccuracySec=100ms systemctl poweroff")
    with anyio.fail_after(180):
        while vm.alive():
            await anyio.sleep(0.25)
    print(f"[test] {vm.name} powered itself off")


async def test(vms: Machines) -> None:
    async with anyio.create_task_group() as tg:
        for name in ("nixos", "leap", "vyos"):
            tg.start_soon(powers_off, vms[name])
