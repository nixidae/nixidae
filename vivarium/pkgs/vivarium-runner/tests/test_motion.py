"""What `vm.motion` tells the guest's sensor."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from vivarium_runner import MachineError, Motion, Position, Screen, View
from vivarium_runner.capability import Controls, Screen as Device

if TYPE_CHECKING:
    from pathlib import Path

    from vivarium_runner import Machine
    from vivarium_runner.display import InputEvent

pytestmark = pytest.mark.anyio


class FakeDevice:
    async def screendump(self, path: Path, png: bool = True) -> None: ...

    async def sendkey(self, keys: str) -> None: ...

    async def input(self, events: list[InputEvent], pointer: bool = False) -> None: ...


class FakeFiles:
    def __init__(self, *there: str) -> None:
        self.there = there
        self.written: list[str] = []

    async def exists(self, path: str) -> bool:
        return path in self.there

    async def write_text(self, path: str, text: str) -> None:
        self.written.append(f"{path}: {text}")


def phone(files: FakeFiles) -> Motion:
    fake = SimpleNamespace(name="a", files=files, spec=SimpleNamespace(backend="uml"), controls=Controls())
    return Motion(cast("Machine", fake))


async def test_a_turn_moves_gravity_to_another_axis() -> None:
    files = FakeFiles("/etc/vivarium/accelerometer")
    await phone(files).turn("left-up")
    assert files.written == ["/run/vivarium/accelerometer: 1 0 0\n"]


async def test_a_guest_without_the_sensor_names_the_option() -> None:
    files = FakeFiles()
    with pytest.raises(MachineError, match=r"vivarium\.sensors\.accelerometer.*this guest is uml"):
        await phone(files).turn("normal")
    assert files.written == []


async def test_near_and_away_set_the_proximity_sensor() -> None:
    files = FakeFiles("/etc/vivarium/proximity")
    await phone(files).near()
    await phone(files).away()
    assert files.written == ["/run/vivarium/proximity: 100\n", "/run/vivarium/proximity: 0\n"]


async def test_an_accelerometer_is_no_proximity_sensor() -> None:
    files = FakeFiles("/etc/vivarium/accelerometer")
    with pytest.raises(MachineError, match=r"has no proximity: set `vivarium\.sensors\.proximity`"):
        await phone(files).near()
    assert files.written == []


@pytest.mark.parametrize("x", [301, -301, math.inf, math.nan])
async def test_what_the_sensor_cannot_say_is_refused(x: float) -> None:
    with pytest.raises(ValueError, match="more than"):
        await phone(FakeFiles("/etc/vivarium/accelerometer")).accelerate(x, 0, 0)


async def test_an_unknown_position_is_refused() -> None:
    with pytest.raises(ValueError, match="sideways"):
        await phone(FakeFiles()).turn("sideways")


async def test_an_acceleration_that_is_no_turn_leaves_the_screen() -> None:
    motion = phone(FakeFiles("/etc/vivarium/accelerometer"))
    screen = Device(FakeDevice(), 10, 20, False, None, None)
    vm = cast("SimpleNamespace", motion.vm)
    vm.controls = Controls(screen=screen)
    vm.screen = Screen(motion.vm)
    await motion.turn("right-up")
    assert vm.screen.size == (20, 10)
    await motion.accelerate(0, 0, -1)
    assert screen.held.position is Position.RIGHT_UP


async def test_a_picture_from_before_a_turn_takes_no_coordinate() -> None:
    motion = phone(FakeFiles("/etc/vivarium/accelerometer"))
    vm = cast("SimpleNamespace", motion.vm)
    vm.controls = Controls(screen=Device(FakeDevice(), 10, 20, False, None, None))
    vm.screen = Screen(motion.vm)
    before = View.of(vm.screen.size)
    assert vm.screen.at(str(before), 3, 4) == (3, 4)
    await motion.turn("left-up")
    with pytest.raises(MachineError, match="held normal, and it is left-up now"):
        vm.screen.at(before, 3, 4)
