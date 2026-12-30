"""``vm.mouse``: a mouse that tells the guest how far it moved."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

import anyio

from .. import display
from ..capability import ControlError
from ..errors import MachineError

if TYPE_CHECKING:
    from ..machine import Machine

RATE: Final = 125
"""Reports a second while the mouse moves, as a USB mouse sends."""


@dataclass(frozen=True, slots=True)
class Mouse:
    """A guest's relative mouse: ``vm.mouse``. A QEMU guest with ``vivarium.display.mouse`` has one.

    It gives distances and never a place, as the mouse on a desk does. The guest decides how many pixels a distance is:
    a compositor may accelerate a fast movement. To know where its pointer is, push it into a corner first::

        await vm.mouse.move(-10_000, -10_000)

    To click at a place, use :meth:`Screen.click <vivarium_runner.Screen.click>`.
    """

    vm: Machine

    async def _send(self, events: list[display.InputEvent]) -> None:
        screen = self.vm.controls.screen
        if screen is None or not screen.mouse:
            raise MachineError(
                f"[{self.vm.name}] has no relative mouse: set `vivarium.display.enable` and `vivarium.display.mouse`, "
                f'which need `vivarium.backend = "qemu"` (this guest is {self.vm.spec.backend})'
            )
        try:
            await screen.device.input(events)
        except ControlError as error:
            raise MachineError(f"[{self.vm.name}] {error}") from error

    async def move(self, dx: int, dy: int, seconds: float = 0) -> None:
        """Move by *dx* to the right and *dy* down, in the mouse's own steps.

        One report, or an even movement of *seconds*. A slow host sends fewer reports, and the distance stays the same.
        """
        start = anyio.current_time()
        sent, step = (0, 0), 1
        while step < RATE * seconds:
            await anyio.sleep_until(start + step / RATE)
            done = min((anyio.current_time() - start) / seconds, 1.0)
            sent = await self._to((round(dx * done), round(dy * done)), sent)
            step = max(step + 1, math.ceil((anyio.current_time() - start) * RATE))
        await anyio.sleep_until(start + seconds)
        await self._to((dx, dy), sent)

    async def _to(self, there: tuple[int, int], sent: tuple[int, int]) -> tuple[int, int]:
        await self._send(display.motion_events(there[0] - sent[0], there[1] - sent[1]))
        return there

    async def press(self, button: display.Button | str = display.Button.LEFT) -> None:
        """Hold a button down."""
        await self._send(display.button_events(display.Button(button), True))

    async def release(self, button: display.Button | str = display.Button.LEFT) -> None:
        """Let a button go."""
        await self._send(display.button_events(display.Button(button), False))

    async def click(self, button: display.Button | str = display.Button.LEFT, count: int = 1) -> None:
        """Click where the guest's pointer is; *count* 2 is a double click."""
        for _ in range(count):
            await self.press(button)
            await self.release(button)
            await anyio.sleep(0.05)

    async def scroll(self, clicks: int) -> None:
        """Turn the wheel: positive scrolls down."""
        button = display.Button.WHEEL_DOWN if clicks > 0 else display.Button.WHEEL_UP
        for _ in range(abs(clicks)):
            await self.press(button)
            await self.release(button)
