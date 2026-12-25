"""`vm.units` against a real systemd: jobs that are waited for, and transient units."""

from __future__ import annotations

import time

from vivarium_runner import FileKind, MachineError, Machines

SOCKET = "/run/probe.sock"
OUTPUT = "/tmp/said"


async def test(vms: Machines) -> None:
    one = vms.one

    started = time.monotonic()
    await one.units.start("slow", wait=60)
    if await one.units.state("slow") != "active":
        raise AssertionError("a start that was waited for returned before the unit was active")
    print(f"[test] a waited start took {time.monotonic() - started:.1f}s, as its 2 s command does")
    await one.units.stop("slow", wait=60)
    if (state := await one.units.state("slow")) != "inactive":
        raise AssertionError(f"slow is {state} after a stop that was waited for")

    try:
        await one.units.start("refuses", wait=60)
    except MachineError as error:
        if "failed" not in str(error):
            raise
        print("[test] a waited start of a unit that fails raises")
    else:
        raise AssertionError("a start of a unit that fails returned")

    await one.units.run("listener", ["socat", f"UNIX-LISTEN:{SOCKET},fork", "PIPE"])
    await one.files.wait(SOCKET, FileKind.SOCKET, timeout=30)
    await one.units.stop("listener", wait=30)
    if (state := await one.units.state("listener")) != "inactive":
        raise AssertionError(f"listener is {state} after its stop")
    await one.units.run("listener", ["true"])
    print("[test] a transient unit ran, stopped, and gave its name back")

    await one.files.write_bytes(OUTPUT, b"", mode=0o666)
    script = 'echo "$GREETING from $(id -un) in $PWD"'
    await one.units.run(
        "speaker", ["sh", "-c", script], env={"GREETING": "hello $HOME"}, cwd="/home", user="tester", output=OUTPUT
    )

    async def said() -> str | None:
        return (await one.files.read_text(OUTPUT)).strip() or None

    heard = await one.until("speaker to write", said, 30, poll=0.2)
    # systemd expands `$HOME` in a command line, never in an environment value.
    if heard != "hello $HOME from tester in /home":
        raise AssertionError(f"speaker said {heard!r}")
    print("[test] a transient unit got its environment, directory, user and output file")

    try:
        await one.units.run("nothing", ["no-such-program"])
    except (MachineError, OSError) as error:
        print(f"[test] a program that is not there: {error}")
    else:
        raise AssertionError("a unit ran a program that is not there")
