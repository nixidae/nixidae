"""``vm.motion``: how the guest's device is held, as its accelerometer and its proximity sensor feel it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from ..errors import MachineError
from ..picture import Position

if TYPE_CHECKING:
    from ..machine import Machine

# modules/sensors.nix makes a sensor's file in the first, and reads the one in the second.
MARKERS: Final = "/etc/vivarium"
HELD: Final = "/run/vivarium"

NEAR: Final = 100
"""What the proximity sensor reports with something near. modules/sensors.nix puts the level between it and 0."""

MOST: Final = 300
"""The largest acceleration in g that the sensor's 16-bit report holds, rounded down."""

GRAVITY: Final = {
    Position.NORMAL: (0, -1, 0),
    Position.LEFT_UP: (1, 0, 0),
    Position.RIGHT_UP: (-1, 0, 0),
    Position.BOTTOM_UP: (0, 1, 0),
}
"""What the sensor reports in each position, in g."""


@dataclass(frozen=True, slots=True)
class Motion:
    """The way a guest's device is held: ``vm.motion``.

    A QEMU guest with ``vivarium.sensors.accelerometer`` can turn, and one with ``vivarium.sensors.proximity`` can be
    held against something.

    ``vm.screen`` and ``vm.touch`` follow a turn: the picture is what a person who holds the device so sees, and a point
    is where that person points::

        await vm.motion.turn("left-up")
        await vm.touch.tap_text("settings")

    A desktop that did not turn its picture lies on its side there, as it does for that person.
    """

    vm: Machine

    async def turn(self, position: Position | str) -> None:
        """Hold the device still in *position*: ``normal``, or with its left edge, right edge or bottom up.

        The names are ``iio-sensor-proxy``'s. The sensor reports it within 0.1 s; a desktop may wait before it follows.
        """
        await self.accelerate(*GRAVITY[Position(position)])
        if self.vm.controls.screen is not None:
            self.vm.screen.turn(position)

    async def accelerate(self, x: float, y: float, z: float) -> None:
        """Make the sensor report *x*, *y* and *z*, in g, until the next call. ``vm.screen`` stays as it is.

        A device at rest reports 1 g of gravity: ``(0, 0, -1)`` is one that lies face down.
        """
        if not all(abs(axis) <= MOST for axis in (x, y, z)):
            raise ValueError(f"({x}, {y}, {z}) g is more than the sensor's {MOST}")
        await self._measure("accelerometer", f"{x} {y} {z}")

    async def near(self) -> None:
        """Hold the device against something, as against an ear in a call, until :meth:`away`.

        ``iio-sensor-proxy`` asks the sensor every 0.7 s, and only while a client claims it.
        """
        await self._measure("proximity", f"{NEAR}")

    async def away(self) -> None:
        """Take the device away from what :meth:`near` held it against. A guest boots so."""
        await self._measure("proximity", "0")

    async def _measure(self, sensor: str, value: str) -> None:
        if not await self.vm.files.exists(f"{MARKERS}/{sensor}"):
            raise MachineError(
                f"[{self.vm.name}] has no {sensor}: set `vivarium.sensors.{sensor}`, "
                f'which needs `vivarium.backend = "qemu"` (this guest is {self.vm.spec.backend})'
            )
        await self.vm.files.write_text(f"{HELD}/{sensor}", f"{value}\n")
