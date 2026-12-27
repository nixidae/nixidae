"""`vm.proc` against real processes: a service's, and a transient unit's."""

from __future__ import annotations

import signal

from vivarium_runner import MachineError, Machines


async def test(vms: Machines) -> None:
    one = vms.one

    await one.units.run("napper", ["sleep", "1234"], env={"GREETING": "a = b"}, user="tester")
    pid = await one.units.main_pid("napper")
    [napper] = await one.proc.find("sleep", command="1234")
    if (napper["pid"], napper["ppid"], napper["argv"][1:]) != (pid, 1, ("1234",)):
        raise AssertionError(f"napper is {napper}, and its main pid {pid}")
    if pid not in {child["pid"] for child in await one.proc.find(parent=1)}:
        raise AssertionError(f"{pid} is not among systemd's children")
    if await one.proc.count("sleep 1234") != 1 or await one.proc.count("no-such-program"):
        raise AssertionError("the count of napper's processes is wrong")
    if (greeting := (await one.proc.environment(pid)).get("GREETING")) != "a = b":
        raise AssertionError(f"napper's GREETING is {greeting!r}")
    if not (program := await one.proc.program(pid)).startswith("/nix/store/"):
        raise AssertionError(f"napper runs {program}")
    print(f"[test] napper is process {pid}, and runs {program}")

    await one.proc.signal(pid, signal.SIGSTOP)
    if not await one.proc.alive(pid):
        raise AssertionError("a stopped process is taken for dead")
    status = await one.files.read_text(f"/proc/{pid}/status")
    if "T (stopped)" not in status:
        raise AssertionError(f"napper did not stop:\n{status}")
    await one.proc.signal(pid, signal.SIGCONT)
    try:
        await one.proc.wait_gone(pid, timeout=1)
    except MachineError as error:
        print(f"[test] {error}")
    else:
        raise AssertionError("a live process is gone")
    await one.proc.signal(pid, signal.SIGKILL)
    await one.proc.wait_gone(pid, timeout=30)
    try:
        await one.proc.signal(pid, signal.SIGTERM)
    except MachineError as error:
        if "No such process" not in str(error):
            raise
    else:
        raise AssertionError("a process that is gone took a signal")
    print("[test] napper stopped, went on, and died; a signal to a dead process is an error")

    cpus = await one.proc.cpus()
    if str(cpus) != (nproc := (await one.succeed("nproc")).stdout.strip()):
        raise AssertionError(f"{cpus} processors, and nproc says {nproc}")
    before = (await one.proc.pressure("cpu"))["some"]["total"]
    loops = [f"loop-{n}" for n in range(2 * cpus)]
    for loop in loops:
        await one.units.run(loop, ["sh", "-c", "while :; do :; done"])

    async def busy() -> float | None:
        some = (await one.proc.pressure("cpu"))["some"]
        return some["avg10"] if some["avg10"] > 10 and some["total"] > before else None

    pressure = await one.until("the processors to be busy", busy, 60)
    for loop in loops:
        await one.units.stop(loop, wait=30)
    print(f"[test] {len(loops)} loops on {cpus} processors: a CPU pressure of {pressure} %")
