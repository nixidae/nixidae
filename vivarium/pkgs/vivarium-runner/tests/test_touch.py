"""Which fingers `vm.touch` puts down and lifts, on a touchscreen that only records."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import anyio
import anyio.lowlevel
import pytest
from vivarium_runner import MachineError, Position, Touch
from vivarium_runner.capability import ControlError, Controls, Screen, Touchscreen

if TYPE_CHECKING:
    from pathlib import Path

    from vivarium_runner import Machine
    from vivarium_runner.display import InputEvent

pytestmark = pytest.mark.anyio


class FakeDevice:
    def __init__(self) -> None:
        self.reports: list[list[str]] = []
        self.refuses = False
        self.ids: list[object] = []

    async def input(self, events: list[InputEvent], pointer: bool = False) -> None:
        assert not pointer
        if self.refuses:
            raise ControlError("the monitor is gone")
        # QEMU's monitor takes a moment, and another gesture runs meanwhile.
        await anyio.lowlevel.checkpoint()
        self.reports.append([_name(event) for event in events])
        self.ids += [event["data"]["tracking-id"] for event in events if event["data"].get("type") == "begin"]

    async def screendump(self, path: Path, png: bool = True) -> None: ...

    async def sendkey(self, keys: str) -> None: ...


def _name(event: InputEvent) -> str:
    data = event["data"]
    if event["type"] == "btn":
        return f"{data['button']} {'down' if data['down'] else 'up'}"
    return f"{data['axis']} {data['value']}" if data["type"] == "data" else f"{data['type']} {data['slot']}"


def phone(device: FakeDevice, touch: bool = True) -> Touch:
    screen = Screen(device, 101, 201, False, Touchscreen(device) if touch else None, None)
    fake = SimpleNamespace(name="a", controls=Controls(screen=screen), spec=SimpleNamespace(backend="qemu"))
    return Touch(cast("Machine", fake))


async def test_a_tap_is_a_touch_and_its_end() -> None:
    device = FakeDevice()
    await phone(device).tap(0, 200)
    assert device.reports == [["begin 0", "x 0", "y 32767", "touch down"], ["end 0", "touch up"]]


async def test_a_second_hand_takes_free_slots_and_the_touch_ends_with_the_last_finger() -> None:
    device = FakeDevice()
    touch = phone(device)
    async with touch.hand() as left:
        await left.place((0, 0))
        await touch.tap(100, 200)
        await left.lift()
    names = [[name for name in report if name[0] not in "xy"] for report in device.reports]
    assert names == [["begin 0", "touch down"], ["begin 1"], ["end 1"], ["end 0", "touch up"]]


async def test_taps_at_once_begin_and_end_the_touch_once() -> None:
    device = FakeDevice()
    touch = phone(device)
    async with anyio.create_task_group() as group:
        for x in range(3):
            group.start_soon(touch.tap, x, x)
    buttons = [name for report in device.reports for name in report if name.startswith("touch")]
    assert buttons == ["touch down", "touch up"] * (len(buttons) // 2)
    down = 0
    for report in device.reports:
        before = down
        down += sum(name.startswith("begin") for name in report) - sum(name.startswith("end") for name in report)
        assert ("touch down" in report) == (before == 0)
        assert ("touch up" in report) == (down == 0)


async def test_the_next_finger_in_a_slot_is_a_new_one() -> None:
    device = FakeDevice()
    touch = phone(device)
    for _ in range(12):
        await touch.tap(1, 1)
    assert device.ids == [*range(11), 0]


async def test_a_lift_that_hangs_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vivarium_runner.guest.touch.LIFT_WITHIN", 0.01)
    device = FakeDevice()
    with pytest.raises(MachineError, match="did not lift"):
        async with phone(device).hand() as hand:
            await hand.place((1, 1))
            monkeypatch.setattr(device, "input", lambda *_: anyio.sleep_forever())


async def test_a_fraction_of_the_last_pixel_is_on_the_screen() -> None:
    device = FakeDevice()
    await phone(device).tap(100.9, 200.9)
    assert device.reports[0][1:3] == ["x 32767", "y 32767"]


async def test_a_hand_that_fails_lifts_its_fingers() -> None:
    device = FakeDevice()
    touch = phone(device)
    with pytest.raises(LookupError):
        async with touch.hand() as hand:
            await hand.place((1, 1), (2, 2))
            raise LookupError
    assert device.reports[-1] == ["end 0", "end 1", "touch up"]


async def test_no_more_than_ten_fingers() -> None:
    async with phone(FakeDevice()).hand() as hand:
        await hand.place(*[(i, i) for i in range(10)])
        with pytest.raises(MachineError, match="10 fingers"):
            await hand.place((50, 50))


async def test_a_lifted_finger_cannot_move() -> None:
    async with phone(FakeDevice()).hand() as hand:
        (finger,) = await hand.place((1, 1))
        await hand.lift(finger)
        with pytest.raises(MachineError, match="not on the screen"):
            await hand.move({finger: (2, 2)})


async def test_a_point_off_the_screen_puts_no_finger_down() -> None:
    device = FakeDevice()
    with pytest.raises(ValueError, match="off a screen"):
        await phone(device).tap(101, 0)
    assert device.reports == []


async def test_a_tap_follows_how_the_device_is_held() -> None:
    device = FakeDevice()
    touch = phone(device)
    screen = touch.vm.controls.screen
    assert screen is not None
    screen.held.position = Position.LEFT_UP
    await touch.tap(200, 0)
    assert device.reports[0][1:3] == ["x 0", "y 0"]
    with pytest.raises(ValueError, match="off a screen of 201x101"):
        await touch.tap(0, 150)


async def test_a_refusal_is_the_guests_error() -> None:
    device = FakeDevice()
    device.refuses = True
    with pytest.raises(MachineError, match="the monitor is gone"):
        await phone(device).tap(1, 1)


async def test_a_guest_with_no_touchscreen_names_the_option() -> None:
    with pytest.raises(MachineError, match=r"vivarium\.display\.touch"):
        await phone(FakeDevice(), touch=False).tap(1, 1)
