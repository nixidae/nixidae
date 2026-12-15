#!/usr/bin/env python3
"""Does a container with `program` set behave like one process?

The image's entrypoint is `containerWrapper` of tests/program.nix: dinix-boot
as PID 1, with dinix-init's steps and one program, and no dinit.  podman runs
it in a guest, with a read-only root and a tmpfs on /run, as Kubernetes would.

Six claims:

    status    the container exits with the program's status, where dinit
              exits 0 whatever its services did
    init      the directory the configuration asks for exists, with its mode
              and owner, before the program starts
    argument  an argument holding `$` reaches the program as written
    mustExist without the volume it asks for, the container fails before the
              program starts, and says which path
    reap      an orphan reparented to PID 1 is reaped, not left a zombie
    sigterm   `podman stop` ends it at once, with 128 + 15
"""

from __future__ import annotations

import time
from typing import Any

from dinix_settle import until
from vivarium_runner import Machine, MachineError, Machines

# The test's `settings`, as JSON: dev.nix declares its shape.
Settings = dict[str, Any]

# podman's own grace period is 10 seconds. A stop anywhere near it means
# SIGTERM never reached the program and podman fell back to SIGKILL.
STOP_BUDGET_MS = 5000


def run_args(settings: Settings, name: str, mode: str, data: bool = True) -> str:
    return " ".join(
        [
            f"--name {name}",
            "--network none",
            "--read-only",
            "--tmpfs /run",
            "--tmpfs /data" if data else "",
            f"--env PROGRAM_MODE={mode}",
            settings["imageRef"],
        ]
    )


async def exit_code(node: Machine, name: str) -> int:
    done = await node.succeed(f"podman wait --condition exited {name}", timeout=120)
    return int(done.stdout.strip())


async def logs(node: Machine, name: str) -> str:
    return (await node.succeed(f"podman logs {name} 2>&1")).stdout


async def test(vms: Machines) -> None:
    node = vms.node
    settings = vms.settings

    await node.succeed(settings["copyToPodman"], timeout=900)

    # status, init, argument: one run, which ends by itself.
    await node.execute(f"podman run {run_args(settings, 'status', 'status')}", timeout=300)
    code = await exit_code(node, "status")
    output = await logs(node, "status")
    print(f"[test] status: exit {code}\n{output}", flush=True)
    if code != 7:
        raise MachineError(f"[{node.name}] the program exited 7, the container {code}:\n{output}")
    if "state[750 1000:1000]" not in output:
        raise MachineError(f"[{node.name}] /run/state is not 0750 1000:1000 as the program saw it:\n{output}")
    if "argument[cost $HOME]" not in output:
        raise MachineError(f"[{node.name}] the argument did not arrive as written:\n{output}")

    # mustExist: the same image without /data.
    await node.execute(
        f"podman run {run_args(settings, 'nodata', 'status', data=False)}", timeout=300
    )
    code = await exit_code(node, "nodata")
    output = await logs(node, "nodata")
    print(f"[test] mustExist: exit {code}\n{output}", flush=True)
    if code == 0 or "/data" not in output or "argument[" in output:
        raise MachineError(
            f"[{node.name}] without /data the container should fail before the program, naming the path; exit {code}:\n{output}"
        )

    # reap: the orphan's sleep ends after a second; PID 1 must collect it.
    await node.succeed(f"podman run --detach {run_args(settings, 'orphan', 'orphan')}", timeout=300)
    pid = (await node.succeed("podman inspect --format '{{.State.Pid}}' orphan")).stdout.strip()

    async def reaped() -> tuple[bool, str]:
        # PID 1's children, with the state of each. An unreaped orphan stays
        # there as a zombie for good. ps, because the guest kernel has no
        # /proc/<pid>/task/<tid>/children (CONFIG_PROC_CHILDREN).
        done = await node.execute(f"ps -o pid=,stat=,comm= --ppid {pid}")
        children = done.stdout.strip()
        ended = "orphan-ended" in await logs(node, "orphan")
        alone = len(children.splitlines()) == 1 and " Z" not in children
        return ended and alone, f"orphan ended: {ended}; children: {children or '(none)'}"

    await until("PID 1 to be left with the program alone", reaped, 30, node)
    print("[test] reap: the orphan was collected", flush=True)

    # sigterm: the program has no handler, so SIGTERM ends it with 143.
    started = time.monotonic()
    await node.succeed("podman stop --time 10 orphan", timeout=60)
    elapsed_ms = int((time.monotonic() - started) * 1000)
    code = await exit_code(node, "orphan")
    print(f"[test] sigterm: exit {code} after {elapsed_ms} ms", flush=True)
    if code != 143:
        raise MachineError(f"[{node.name}] SIGTERM should end the container with 143, not {code}")
    if elapsed_ms > STOP_BUDGET_MS:
        raise MachineError(f"[{node.name}] podman stop took {elapsed_ms} ms, so it fell back to SIGKILL")
