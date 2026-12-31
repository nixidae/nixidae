"""A guest that is turned: what its sensor service tells a desktop, and its screen as the person who holds it sees it.

The negatives: a desktop that did not turn has no upright text, a picture from
before the turn takes no tap, and a guest with no sensor refuses.
"""

from __future__ import annotations

import re
import struct
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from vivarium_runner import Machine, MachineError, Machines, Position

SENSORS = "/sys/bus/iio/devices"
TOLD = "/root/sensor"
WIDTH, HEIGHT = 768, 1024
GRAVITY = 9.80665
EV_ABS, X, Y = 3, 0x35, 0x36
FBCON = {Position.NORMAL: 0, Position.RIGHT_UP: 1, Position.BOTTOM_UP: 2, Position.LEFT_UP: 3}
"""The console's `rotate_all`: quarter turns clockwise."""


@asynccontextmanager
async def tells(phone: Machine, wanted: str) -> AsyncIterator[None]:
    """Wait at the block's end until `iio-sensor-proxy` told its client *wanted*, after the block began."""
    before = len(await phone.files.read_text(TOLD))
    yield

    async def check() -> bool | None:
        return wanted in (await phone.files.read_text(TOLD))[before:] or None

    await phone.until(f"the sensor service tells {wanted}", check, 20, 0.2, lambda: phone.files.read_text(TOLD))


async def device(phone: Machine, name: str) -> str:
    """The directory of the kernel's sensor *name*, once it is there: which one is `iio:device0` is a race."""

    async def there() -> str | None:
        for entry in await phone.files.names(SENSORS):
            try:
                found = await phone.files.read_text(f"{SENSORS}/{entry}/name")
            except MachineError:
                continue
            if found.strip() == name:
                return f"{SENSORS}/{entry}"
        return None

    return await phone.until(f"the kernel has {name}", there, 60, 0.5)


async def feels(phone: Machine, sensor: str, axis: str) -> float:
    raw, scale = [
        float(await phone.files.read_text(f"{sensor}/{name}")) for name in (f"in_accel_{axis}_raw", "in_accel_scale")
    ]
    return raw * scale


async def touched(phone: Machine, x: int, y: int) -> tuple[float, float]:
    """The pixel of the panel that a tap at (*x*, *y*) reaches, from the guest's evdev."""
    blocks = (await phone.files.read_text("/proc/bus/input/devices")).split("\n\n")
    node = next(found[0] for block in blocks if "MultiTouch" in block and (found := re.search(r"\bevent\d+", block)))
    await phone.files.remove("/root/touched")
    await phone.units.run("touched", ["cat", f"/dev/input/{node}"], output="/root/touched")
    pid = await phone.units.main_pid("touched")
    await phone.wait_until_succeeds(f"ls -l /proc/{pid}/fd | grep -q /dev/input/{node}")
    await phone.touch.tap(x, y)

    async def both() -> tuple[float, float] | None:
        raw = await phone.files.read_bytes("/root/touched")
        axes = {
            code: value
            for *_, kind, code, value in struct.iter_unpack("<qqHHi", raw[: len(raw) // 24 * 24])
            if kind == EV_ABS
        }
        return (axes[X] / 0x7FFF * (WIDTH - 1), axes[Y] / 0x7FFF * (HEIGHT - 1)) if {X, Y} <= axes.keys() else None

    at = await phone.until("the tap arrives", both, 10, 0.2)
    await phone.units.stop("touched", wait=10)
    return at


async def test(vms: Machines) -> None:
    phone, still = vms.phone, vms.still

    sensor = await device(phone, "accel_3d")
    await device(phone, "prox")
    await phone.units.wait("iio-sensor-proxy.service")
    await phone.files.write_text(TOLD, "")
    monitor = [f"/run/current-system/sw/bin/{name}" for name in ("stdbuf", "monitor-sensor")]
    async with tells(phone, "normal"):
        await phone.units.run("listens", [monitor[0], "-oL", monitor[1], "--accel"], output=TOLD)
    for position in (Position.LEFT_UP, Position.BOTTOM_UP, Position.RIGHT_UP, Position.NORMAL):
        async with tells(phone, f"orientation changed: {position}"):
            await phone.motion.turn(position)
    async with tells(phone, "face-down"):
        await phone.motion.accelerate(0, 0, -1)
    print("[test] the sensor service told each of the four positions, and a phone that lies face down")

    await phone.motion.accelerate(0.5, -2, 0)
    seen = [await feels(phone, sensor, axis) for axis in "xyz"]
    # The kernel gives a sensor of g in m/s2.
    if any(abs(one - g * GRAVITY) > 0.1 for one, g in zip(seen, (0.5, -2, 0), strict=True)):
        raise AssertionError(f"the kernel reads {seen} m/s2, not 0.5, -2 and 0 g")
    print(f"[test] the kernel's own device reads {seen} m/s2")

    await phone.units.stop("listens", wait=10)
    await phone.files.write_text(TOLD, "")
    async with tells(phone, "Has proximity sensor (near: 0)"):
        await phone.units.run("feels", [monitor[0], "-oL", monitor[1], "--proximity"], output=TOLD)
    # Twice: a sensor that sticks says the first pair only.
    for _ in range(2):
        async with tells(phone, "Proximity value changed: 1"):
            await phone.motion.near()
        async with tells(phone, "Proximity value changed: 0"):
            await phone.motion.away()
    print("[test] the sensor service told that something is near, and that nothing is")

    await phone.motion.turn("normal")
    await phone.screen.wait(r"root@phone", timeout=120)
    await phone.screen.send_chars("clear; echo answer $((40+2))\n")
    upright = await phone.screen.wait(r"^answer 42$")
    whole = await phone.screen.shot(max_edge=512)
    for position in (Position.LEFT_UP, Position.BOTTOM_UP, Position.RIGHT_UP):
        await phone.motion.turn(position)
        # Once: a picture on its side takes tesseract tens of seconds.
        if position is Position.LEFT_UP and "answer 42" in await phone.screen.text():
            raise AssertionError("the text is upright before the desktop turned")
        await phone.files.write_kernel("/sys/class/graphics/fbcon/rotate_all", f"{FBCON[position]}")
        found = await phone.screen.wait(r"^answer 42$")
        if abs(found.left - upright.left) > 8 or abs(found.top - upright.top) > 8:
            raise AssertionError(f"{position}: the text is at {found}, and was at {upright}")
        size = struct.unpack(">II", (await phone.screen.screenshot(f"{position}")).read_bytes()[16:24])
        if size != phone.screen.size or (size[0] > size[1]) != (position is not Position.BOTTOM_UP):
            raise AssertionError(f"{position}: a picture of {size}, and the screen is {phone.screen.size}")
        reached = await touched(phone, *found.center)
        wanted = position.on_panel(found.center, (WIDTH, HEIGHT))
        if any(abs(one - other) > 1 for one, other in zip(reached, wanted, strict=True)):
            raise AssertionError(f"{position}: a tap at {found.center} reached {reached} of the panel, not {wanted}")
        print(f"[test] {position}: the text is still at {found.center}, and a tap there reaches {reached} of the panel")

    try:
        await whole.tap(1, 1)
    except MachineError as error:
        print(f"[test] a picture from before the turn takes no tap: {error}")
    else:
        raise AssertionError("a picture from before the turn took a tap")

    for option, call in (("accelerometer", still.motion.turn("left-up")), ("proximity", still.motion.near())):
        try:
            await call
        except MachineError as error:
            if f"vivarium.sensors.{option}" not in str(error):
                raise
        else:
            raise AssertionError(f"a guest with no {option} sensor took a value")
    print("[test] a guest with no sensor refuses, and names the option")
