"""Fingers on a guest's touchscreen, and its mouse, read back from the guest's evdev.

A recorder in the guest keeps every event with the kernel's time, so the
positions, the slots, what moves in one report and how long a gesture
takes are all what the guest saw. The negatives: a guest with no pointer
refuses a click, and on a guest with both devices each stays silent
while the other works.
"""

from __future__ import annotations

import math
import re
import statistics
import struct
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import anyio
from vivarium_runner import Machine, MachineError, Machines

EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_TOUCH = 0x110, 0x111, 0x112, 0x14A
REL_X, REL_Y, REL_WHEEL = 0, 1, 8
SLOT, X, Y, TRACKING_ID = 0x2F, 0x35, 0x36, 0x39
TOUCHSCREEN, TABLET, MOUSE = "QEMU Virtio MultiTouch", "QEMU Virtio Tablet", "QEMU Virtio Mouse"
AXIS_MAX = 0x7FFF


@dataclass
class Report:
    """What the device said up to one SYN_REPORT."""

    time: float
    keys: list[tuple[int, int]] = field(default_factory=list)
    fingers: dict[int, dict[int, int]] = field(default_factory=dict)
    """The changed axes of each slot."""
    moved: dict[int, int] = field(default_factory=dict)
    """How far each relative axis went."""


def reports(raw: bytes) -> list[Report]:
    out: list[Report] = []
    now, slot = Report(0), 0
    for seconds, micros, kind, code, value in struct.iter_unpack("<qqHHi", raw[: len(raw) // 24 * 24]):
        if kind == EV_SYN:
            now.time = seconds + micros / 1e6
            out.append(now)
            now = Report(0)
        elif kind == EV_KEY:
            now.keys.append((code, value))
        elif kind == EV_REL:
            now.moved[code] = value
        elif kind == EV_ABS and code == SLOT:
            slot = value
        elif kind == EV_ABS:
            now.fingers.setdefault(slot, {})[code] = value
    return out


async def node(vm: Machine, name: str) -> str:
    async def check() -> str | None:
        blocks = (await vm.files.read_text("/proc/bus/input/devices")).split("\n\n")
        found = next((re.search(r"\bevent\d+", block) for block in blocks if name in block), None)
        return found[0] if found else None

    return await vm.until(f"the event node of {name}", check, 30)


@asynccontextmanager
async def recorded(vm: Machine, name: str) -> AsyncIterator[list[Report]]:
    """What device *name* reports inside the block, filled in at its end."""
    device, out = await node(vm, name), f"/root/{name.split()[-1]}"
    unit = f"record-{device}"
    await vm.files.remove(out)
    await vm.units.run(unit, ["cat", f"/dev/input/{device}"], output=out)
    pid = await vm.units.main_pid(unit)
    await vm.wait_until_succeeds(f"ls -l /proc/{pid}/fd | grep -q /dev/input/{device}")
    seen: list[Report] = []
    yield seen
    await anyio.sleep(0.2)
    await vm.units.stop(unit, wait=10)
    seen += reports(await vm.files.read_bytes(out))


def expect(what: str, seen: object, wanted: object) -> None:
    if seen != wanted:
        raise AssertionError(f"{what}: {seen}, not {wanted}")


def near(what: str, seen: float, wanted: float, slack: float) -> None:
    if abs(seen - wanted) > slack:
        raise AssertionError(f"{what}: {seen:.3f}, not {wanted} within {slack}")


def lasts(what: str, seen: float, wanted: float) -> None:
    """Never shorter than told; longer when the host stalls."""
    if not wanted - 0.05 <= seen <= wanted + 0.5:
        raise AssertionError(f"{what}: {seen:.3f} s, not {wanted}")


async def relative_mouse(pc: Machine) -> None:
    async with recorded(pc, TABLET) as pointed, recorded(pc, MOUSE) as moved:
        await pc.mouse.move(-7, 3)
        await pc.mouse.move(300, -100, seconds=0.5)
        for button in ("left", "right", "middle"):
            await pc.mouse.click(button)
        await pc.mouse.scroll(2)
        await pc.mouse.scroll(-1)
    expect("the pointer while the mouse works", pointed, [])
    expect("one short movement", moved[0].moved, {REL_X: -7, REL_Y: 3})
    slow = [report for report in moved[1:] if {REL_X, REL_Y} & report.moved.keys()]
    total = tuple(sum(report.moved.get(axis, 0) for report in slow) for axis in (REL_X, REL_Y))
    expect("the whole of a slow movement", total, (300, -100))
    if len(slow) < 10:
        raise AssertionError(f"a movement of 0.5 s made {len(slow)} reports")
    pressed = [key for report in moved for key in report.keys]
    expect("three clicks", pressed, [(b, down) for b in (BTN_LEFT, BTN_RIGHT, BTN_MIDDLE) for down in (1, 0)])
    turned = [report.moved[REL_WHEEL] for report in moved if REL_WHEEL in report.moved]
    expect("the wheel", turned, [-1, -1, 1])
    print(f"[test] the mouse moved, clicked and turned its wheel, a slow movement in {len(slow)} reports")

    async with recorded(pc, TABLET) as pointed, recorded(pc, MOUSE) as moved:
        await pc.screen.click(100, 100)
    expect("the mouse during a click at a place", moved, [])
    expect("the pointer's button", [k for r in pointed for k in r.keys], [(BTN_LEFT, 1), (BTN_LEFT, 0)])
    print("[test] a click at a place reaches only the pointer")


async def test(vms: Machines) -> None:
    await relative_mouse(vms.pc)
    phone, desk = vms.phone, vms.desk
    width, height = phone.screen.size

    async with recorded(phone, TOUCHSCREEN) as seen:
        await phone.touch.tap(width - 1, height - 1)
        await phone.touch.tap(0, 0)
    expect("two taps", len(seen), 4)
    expect("a finger at the last corner", seen[0].fingers, {0: {TRACKING_ID: 0, X: AXIS_MAX, Y: AXIS_MAX}})
    expect("a touch begins", seen[0].keys, [(BTN_TOUCH, 1)])
    expect("a touch ends", (seen[1].fingers, seen[1].keys), ({0: {TRACKING_ID: -1}}, [(BTN_TOUCH, 0)]))
    expect("a finger at the first corner", seen[2].fingers, {0: {TRACKING_ID: 1, X: 0, Y: 0}})
    print("[test] taps reached both corners exactly, and the finger left each time")

    async with recorded(phone, TOUCHSCREEN) as seen:
        await phone.touch.swipe((540, 2000), (540, 400), seconds=0.5)
    lasts("a swipe takes its time", seen[-2].time - seen[0].time, 0.5)
    # Less than the 0.3 s of the rest below, which the guest takes for a stop.
    near("the finger lifts while it moves", seen[-1].time - seen[-2].time, 0, 0.1)
    near("the finger ends where told", seen[-2].fingers[0][Y] / AXIS_MAX * (height - 1), 400, 1)
    if len(seen) < 10:
        raise AssertionError(f"a swipe of 0.5 s made {len(seen)} reports")
    # Each report against its own time, and the median: a loaded host delivers some late.
    behind = statistics.median(
        report.fingers[0][Y] / AXIS_MAX * (height - 1) - (2000 - 3200 * (report.time - seen[0].time))
        for report in seen[1:-1]
    )
    near("an even speed", behind, 0, 40)
    print(f"[test] a swipe of 0.5 s arrived as {len(seen)} reports at an even speed")

    async with recorded(phone, TOUCHSCREEN) as seen:
        await phone.touch.swipe((540, 2000), (540, 1000), seconds=0.2, press=0.6, rest=0.3)
    lasts("held before it moves", seen[1].time - seen[0].time, 0.6)
    lasts("held before it lifts", seen[-1].time - seen[-2].time, 0.3)
    print("[test] a finger held still before and after its movement")

    async with recorded(phone, TOUCHSCREEN) as seen:
        await phone.touch.pinch((540, 1170), 200, 800, turn=90)
    where: dict[int, dict[int, int]] = {0: {}, 1: {}}
    spans: list[tuple[float, float]] = []
    for report in seen[:-1]:
        for slot, axes in report.fingers.items():
            where[slot] |= axes
        across = (where[1][X] - where[0][X]) / AXIS_MAX * (width - 1)
        down = (where[1][Y] - where[0][Y]) / AXIS_MAX * (height - 1)
        spans.append((math.hypot(across, down), math.degrees(math.atan2(down, across))))
    expect("both fingers begin in one report", sorted(seen[0].fingers), [0, 1])
    if any(sorted(report.fingers) != [0, 1] for report in seen[2:-2]):
        raise AssertionError("a pinch moved one finger at a time")
    near("fingers apart at the start", spans[0][0], 200, 2)
    near("fingers apart at the end", spans[-1][0], 800, 2)
    near("turned", spans[-1][1] - spans[0][1], 90, 1)
    expect("both fingers leave", seen[-1].fingers, {slot: {TRACKING_ID: -1} for slot in (0, 1)})
    print(f"[test] a pinch moved two fingers at once, in {len(seen)} reports")

    async with recorded(phone, TOUCHSCREEN) as seen, anyio.create_task_group() as group:
        group.start_soon(phone.touch.long_press, 100, 100, 0.5)
        await anyio.sleep(0.2)
        await phone.touch.tap(900, 900)
    expect("a tap beside a held finger", [sorted(report.fingers) for report in seen], [[0], [1], [1], [0]])
    expect("one touch in all", [key for report in seen for key in report.keys], [(BTN_TOUCH, 1), (BTN_TOUCH, 0)])
    print("[test] two gestures at once share the touchscreen")

    async with recorded(phone, TOUCHSCREEN) as seen:
        try:
            async with phone.touch.hand() as hand:
                await hand.place((10, 10), (20, 20), (30, 30))
                raise LookupError
        except LookupError:
            pass
    expect("fingers after an error", sorted(seen[-1].fingers), [0, 1, 2])
    print("[test] an error lifts every finger")

    shot = await phone.screen.shot(max_edge=1280)
    size = struct.unpack(">II", shot.path.read_bytes()[16:24])
    expect("a small picture's size", (size, str(shot.view)), ((591, 1280), "1080x2340+0+0@591x1280"))
    async with recorded(phone, TOUCHSCREEN) as seen:
        await shot.tap(147, 960)
    near("across", seen[0].fingers[0][X] / AXIS_MAX * (width - 1), 147.5 / 591 * 1080, 1)
    near("down", seen[0].fingers[0][Y] / AXIS_MAX * (height - 1), 960.5 / 1280 * 2340, 1)
    print("[test] a tap in a small picture reaches the pixel it shows")

    try:
        await phone.touch.tap(width, 0)
    except ValueError as error:
        print(f"[test] a tap off the screen is refused: {error}")
    else:
        raise AssertionError("a tap off the screen passed")

    try:
        await phone.screen.click(10, 10)
    except MachineError as error:
        if "vivarium.display.pointer" not in str(error):
            raise
    else:
        raise AssertionError("a guest with no pointer took a click")
    print("[test] a guest with no pointer refuses a click and names the option")

    await phone.screen.wait(r"root@phone", timeout=120)
    await phone.screen.send_chars("echo $((40+2)) > /root/typed\n")
    await phone.wait_until_succeeds("grep -qx 42 /root/typed", timeout=30)
    print("[test] the keyboard types")

    async with recorded(desk, TOUCHSCREEN) as touched, recorded(desk, TABLET) as pointed:
        await desk.screen.click(100, 100)
    expect("the touchscreen during a click", touched, [])
    expect("the pointer's button", [k for r in pointed for k in r.keys], [(BTN_LEFT, 1), (BTN_LEFT, 0)])
    async with recorded(desk, TOUCHSCREEN) as touched, recorded(desk, TABLET) as pointed:
        await desk.touch.tap(100, 100)
    expect("the pointer during a tap", pointed, [])
    expect("the touchscreen's button", [k for r in touched for k in r.keys], [(BTN_TOUCH, 1), (BTN_TOUCH, 0)])
    print("[test] a click reaches only the pointer, and a tap only the touchscreen")
