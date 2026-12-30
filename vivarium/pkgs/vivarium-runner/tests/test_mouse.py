"""What `vm.mouse` sends, on a mouse that only records."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from vivarium_runner import MachineError, Mouse
from vivarium_runner.capability import ControlError, Controls, Screen

if TYPE_CHECKING:
    from pathlib import Path

    from vivarium_runner import Machine
    from vivarium_runner.display import InputEvent

pytestmark = pytest.mark.anyio


class FakeDevice:
    def __init__(self) -> None:
        self.reports: list[list[dict[str, object]]] = []
        self.refuses = False

    async def input(self, events: list[InputEvent], pointer: bool = False) -> None:
        assert not pointer
        if self.refuses:
            raise ControlError("the monitor is gone")
        self.reports.append([event["data"] for event in events])

    async def screendump(self, path: Path, png: bool = True) -> None: ...

    async def sendkey(self, keys: str) -> None: ...


def desk(device: FakeDevice, mouse: bool = True) -> Mouse:
    screen = Screen(device, 101, 201, True, None, None, mouse=mouse)
    fake = SimpleNamespace(name="a", controls=Controls(screen=screen), spec=SimpleNamespace(backend="qemu"))
    return Mouse(cast("Machine", fake))


async def test_a_movement_is_one_report() -> None:
    device = FakeDevice()
    await desk(device).move(-7, 3)
    assert device.reports == [[{"axis": "x", "value": -7}, {"axis": "y", "value": 3}]]


async def test_a_slow_movement_adds_up_to_its_distance() -> None:
    device = FakeDevice()
    await desk(device).move(100, -33, seconds=0.1)
    assert len(device.reports) > 1
    moved = [[cast("int", event["value"]) for event in report] for report in device.reports]
    assert [sum(axis) for axis in zip(*moved, strict=True)] == [100, -33]


async def test_the_wheel_turns_down_for_a_positive_number() -> None:
    device = FakeDevice()
    await desk(device).scroll(2)
    await desk(device).scroll(-1)
    pressed = [event["button"] for report in device.reports for event in report if event["down"]]
    assert pressed == ["wheel-down", "wheel-down", "wheel-up"]


async def test_a_guest_without_a_mouse_names_the_option() -> None:
    with pytest.raises(MachineError, match=r"vivarium\.display\.mouse"):
        await desk(FakeDevice(), mouse=False).click()


async def test_a_refusal_names_the_guest() -> None:
    device = FakeDevice()
    device.refuses = True
    with pytest.raises(MachineError, match=r"\[a\] the monitor is gone"):
        await desk(device).move(1, 1)
