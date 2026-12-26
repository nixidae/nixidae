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
    await one.units.start("slow")
    try:
        await one.units.wait_no_jobs(timeout=0.5)
    except MachineError as error:
        if "slow.service" not in str(error):
            raise
    else:
        raise AssertionError("the job queue is empty while slow starts")
    await one.units.wait_no_jobs(timeout=60)
    if (state := await one.units.state("slow")) != "active":
        raise AssertionError(f"slow is {state} with no job left")
    await one.units.stop("slow", wait=60)
    if (state := await one.units.state("slow")) != "inactive":
        raise AssertionError(f"slow is {state} after a stop that was waited for")

    try:
        await one.units.start("refuses", wait=60)
    except MachineError as error:
        if "failed" not in str(error):
            raise
        if (failed := await one.units.failed()) != ["refuses.service"]:
            raise AssertionError(f"these units failed: {failed}") from None
        print("[test] a waited start of a unit that fails raises, and the unit is listed as failed")
    else:
        raise AssertionError("a start of a unit that fails returned")

    await one.units.run("listener", ["socat", f"UNIX-LISTEN:{SOCKET},fork", "PIPE"])
    await one.files.wait(SOCKET, FileKind.SOCKET, timeout=30)
    await one.units.stop("listener", wait=30)
    if (state := await one.units.state("listener")) != "inactive":
        raise AssertionError(f"listener is {state} after its stop")
    await one.units.run("listener", ["sleep", "1"])
    if (ended := await one.units.wait_ended("listener", timeout=30)) != "inactive":
        raise AssertionError(f"listener ended {ended}")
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

    await one.units.run("talker", ["sh", "-c", "echo first 1; sleep 2; echo second 2"])
    if (late := await one.units.wait_message("talker", r"^second \d$", timeout=30)) != "second 2":
        raise AssertionError(f"talker said {late!r}")
    if (heard_all := await one.units.messages("talker", "^(first|second)")) != ["first 1", "second 2"]:
        raise AssertionError(f"talker's messages are {heard_all}")
    if await one.units.messages(pattern="^second \\d$") != ["second 2"]:
        raise AssertionError("a search of the whole journal does not find what talker said")
    await one.units.run("sitter", ["sh", "-c", "echo here; sleep 600"])
    await one.units.wait_message("sitter", "here", timeout=30)
    invocation = (await one.units.info("sitter"))["InvocationID"]
    if "here" not in (now := await one.units.messages("sitter", invocation=invocation)):
        raise AssertionError(f"sitter's running invocation said {now}")
    if other := await one.units.messages("sitter", invocation="0" * 32):
        raise AssertionError(f"an invocation that never ran said {other}")
    if not await one.units.messages("talker", "Started"):
        raise AssertionError("what systemd says about talker is not among its messages")
    if others := await one.units.messages("listener", "second"):
        raise AssertionError(f"listener has talker's messages: {others}")
    if later := await one.units.messages("talker", since=int(time.time()) + 3600):
        raise AssertionError(f"messages from the future: {later}")
    try:
        await one.units.wait_message("talker", "third", timeout=2)
    except MachineError as error:
        if "no message 'third'" not in str(error):
            raise
    else:
        raise AssertionError("a wait for a message nobody wrote returned")
    print("[test] a unit's messages are read, and one to come is waited for")

    try:
        await one.units.run("nothing", ["no-such-program"])
    except (MachineError, OSError) as error:
        print(f"[test] a program that is not there: {error}")
    else:
        raise AssertionError("a unit ran a program that is not there")
