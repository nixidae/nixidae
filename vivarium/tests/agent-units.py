"""The agent queues unit jobs over D-Bus and reads a service's main process."""

from __future__ import annotations

import signal

from vivarium_runner import Machine, Machines

DROPIN = "/run/systemd/system/sleeper.service.d/description.conf"


async def failed(vm: Machine, unit: str) -> bool | None:
    return True if await vm.units.state(unit) == "failed" else None


async def new_pid(vm: Machine, unit: str, before: int) -> int | None:
    pid = await vm.units.main_pid(unit)
    return pid if pid not in (0, before) else None


async def stopped(vm: Machine, unit: str) -> bool | None:
    return True if await vm.units.state(unit) == "inactive" else None


async def reloaded(vm: Machine) -> bool | None:
    return True if (await vm.execute("test -e /run/sleeper-reloaded")).returncode == 0 else None


async def activating(vm: Machine, unit: str) -> bool | None:
    return True if await vm.units.state(unit) == "activating" else None


async def test(vms: Machines) -> None:
    one = vms.one
    if await one.units.main_pid("sleeper") != 0:
        raise AssertionError("sleeper has a main process before any start")

    await one.units.start("sleeper")
    await one.units.wait("sleeper")
    first = await one.units.main_pid("sleeper")
    print(f"[test] sleeper started, main process {first}")

    await one.units.reload("sleeper")
    await one.until("sleeper's ExecReload to run", lambda: reloaded(one), 30)
    if await one.units.main_pid("sleeper") != first:
        raise AssertionError("a reload replaced sleeper's main process")
    print("[test] sleeper reloaded, same main process")

    await one.units.restart("sleeper")
    second = await one.until("a new main process of sleeper", lambda: new_pid(one, "sleeper", first), 30)
    await one.units.wait("sleeper")
    print(f"[test] sleeper restarted, main process {second}")

    await one.units.stop("sleeper")
    await one.until("sleeper to stop", lambda: stopped(one, "sleeper"), 30)
    if await one.units.main_pid("sleeper") != 0:
        raise AssertionError("sleeper has a main process after its stop")
    print("[test] sleeper stopped")

    await one.units.start("waiter")
    await one.until("waiter to activate", lambda: activating(one, "waiter"), 30)
    print("[test] a start of a service that never says ready returned, and the service is activating")
    waiting = await one.units.main_pid("waiter")
    await one.units.restart("waiter")
    await one.until("a new main process of waiter", lambda: new_pid(one, "waiter", waiting), 30)
    await one.units.stop("waiter")
    await one.until("waiter to stop", lambda: stopped(one, "waiter"), 30)
    print("[test] waiter restarted and stopped while it was activating")

    await one.units.start("sleeper")
    await one.units.wait("sleeper")
    await one.units.kill("sleeper", signal.SIGKILL)
    await one.until("sleeper to fail", lambda: failed(one, "sleeper"), 30)
    print("[test] a SIGKILL left sleeper failed")

    await one.files.write_bytes(DROPIN, b"[Unit]\nDescription=reloaded\n")
    await one.units.daemon_reload()
    if (description := (await one.units.info("sleeper"))["Description"]) != "reloaded":
        raise AssertionError(f"sleeper's description is {description!r} after the reload")
    print("[test] a daemon reload read the new drop-in")
