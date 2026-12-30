"""Which fingers `vm.touch` puts down and lifts, on a touchscreen that only records."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from vivarium_runner import MachineError, Touch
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

    async def input(self, events: list[InputEvent], pointer: bool = False) -> None:
        assert not pointer
        if self.refuses:
            raise ControlError("the monitor is gone")
        self.reports.append([_name(event) for event in events])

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


async def test_a_refusal_is_the_guests_error() -> None:
    device = FakeDevice()
    device.refuses = True
    with pytest.raises(MachineError, match="the monitor is gone"):
        await phone(device).tap(1, 1)


async def test_a_guest_with_no_touchscreen_names_the_option() -> None:
    with pytest.raises(MachineError, match=r"vivarium\.display\.touch"):
        await phone(FakeDevice(), touch=False).tap(1, 1)
