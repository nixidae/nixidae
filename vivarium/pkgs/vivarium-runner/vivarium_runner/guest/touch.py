"""``vm.touch``: fingers on the guest's touchscreen."""

from __future__ import annotations

import math
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

import anyio

from .. import display
from ..capability import ControlError, Held
from ..errors import MachineError

if TYPE_CHECKING:
    import re
    from collections.abc import Callable

    from ..capability import Touchscreen
    from ..machine import Machine
    from ..ocr import Text

type Point = tuple[float, float]
"""Screen pixels, (0, 0) top left. A fraction of a pixel is kept."""

RATE: Final = 120
"""Reports a second while a finger moves, as a phone's touchscreen sends."""

LIFT_WITHIN: Final = 5
"""Seconds QEMU's monitor has to take the lift at a gesture's end."""


@dataclass(frozen=True, eq=False, slots=True)
class Finger:
    """One finger that :meth:`Hand.place` put on the screen."""

    slot: int
    tracking_id: int


@dataclass(slots=True)
class Hand:
    """Fingers under the caller's control, from :meth:`Touch.hand`.

    Each call is one report of the touchscreen, so what it moves, moves at once.
    """

    vm: Machine
    panel: Touchscreen
    size: tuple[int, int]
    """The panel's."""
    down: list[Finger] = field(default_factory=list)
    held: Held = field(default_factory=Held)

    async def place(self, *points: Point) -> list[Finger]:
        """Put a finger down on each of *points*."""
        async with self.panel.lock:
            free = [slot for slot in range(display.FINGERS) if slot not in self.panel.down]
            if len(points) > len(free):
                raise MachineError(f"[{self.vm.name}] the touchscreen follows {display.FINGERS} fingers, not one more")
            # A new ID for each: QEMU drops a report when the guest reads none for a while, and after a lost lift the
            # guest would take the next finger in that slot, with the same ID, for the old one moving.
            unused = (one for one in self.panel.ids if one not in self.panel.down.values())
            fingers = [Finger(slot, next(unused)) for slot in free[: len(points)]]
            events = [
                event
                for finger, point in zip(fingers, points, strict=True)
                for event in display.touch_events(
                    finger.slot, finger.tracking_id, display.Contact.BEGIN, self._on_panel(point), self.size
                )
            ]
            if not self.panel.down:
                events += display.button_events(display.TOUCH, True)
            # Before the send: a cancelled call may have reached the guest, and a finger lifted twice does no harm.
            self.panel.down.update((finger.slot, finger.tracking_id) for finger in fingers)
            self.down += fingers
            await self._send(events)
        return fingers

    async def move(self, to: Mapping[Finger, Point]) -> None:
        """Move each finger to its point."""
        self._check(to)
        await self._send(
            [
                event
                for finger, point in to.items()
                for event in display.touch_events(
                    finger.slot, finger.tracking_id, display.Contact.UPDATE, self._on_panel(point), self.size
                )
            ]
        )

    async def lift(self, *fingers: Finger) -> None:
        """Lift *fingers*; with none, all of this hand."""
        lifted = list(fingers or self.down)
        self._check(lifted)
        if not lifted:
            return
        slots = {finger.slot for finger in lifted}
        events = [event for slot in sorted(slots) for event in display.lift_events(slot)]
        async with self.panel.lock:
            if self.panel.down.keys() <= slots:
                events += display.button_events(display.TOUCH, False)
            await self._send(events)
            for slot in slots:
                self.panel.down.pop(slot, None)
        self.down = [finger for finger in self.down if finger not in lifted]

    async def glide(self, at: Callable[[float], Mapping[Finger, Point]], seconds: float) -> None:
        """Move for *seconds*: *at* gives the fingers' points for a time from 0 to 1.

        A slow host sends fewer reports, never a slower movement: each says where the fingers are when it leaves.
        """
        start = anyio.current_time()
        step = 1
        while step < RATE * seconds:
            await anyio.sleep_until(start + step / RATE)
            await self.move(at(min((anyio.current_time() - start) / seconds, 1.0)))
            step = max(step + 1, math.ceil((anyio.current_time() - start) * RATE))
        await anyio.sleep_until(start + seconds)
        await self.move(at(1.0))

    def _on_panel(self, point: Point) -> Point:
        return self.held.position.on_panel(point, self.size)

    def _check(self, fingers: Mapping[Finger, Point] | list[Finger]) -> None:
        if any(finger not in self.down for finger in fingers):
            raise MachineError(f"[{self.vm.name}] that finger is not on the screen")

    async def _send(self, events: list[display.InputEvent]) -> None:
        try:
            await self.panel.device.input(events)
        except ControlError as error:
            raise MachineError(f"[{self.vm.name}] {error}") from error


@dataclass(frozen=True, slots=True)
class Touch:
    """Fingers on a guest's touchscreen: ``vm.touch``. A QEMU guest with ``vivarium.display.touch`` has one.

    Points are screen pixels, the same ones :meth:`Screen.find <vivarium_runner.Screen.find>` boxes. A gesture takes
    its real time, because a guest tells a tap from a long press, and a flick from a drag, by time. On a device that
    :meth:`Motion.turn <vivarium_runner.Motion.turn>` put on its side, up is still up for the person who holds it.
    """

    vm: Machine

    @asynccontextmanager
    async def hand(self) -> AsyncIterator[Hand]:
        """Free fingers, for what no gesture here does.

        Every finger still down at the end is lifted, also after an error. Two hands at once share the screen::

            async with vm.touch.hand() as hand:
                thumb, index = await hand.place((200, 900), (400, 700))
                await hand.move({index: (500, 600)})
                await hand.lift(thumb)
        """
        screen = self.vm.controls.screen
        if screen is None or screen.touch is None:
            raise MachineError(
                f"[{self.vm.name}] has no touchscreen: set `vivarium.display.enable` and `vivarium.display.touch`, "
                f'which need `vivarium.backend = "qemu"` (this guest is {self.vm.spec.backend})'
            )
        hand = Hand(self.vm, screen.touch, (screen.width, screen.height), held=screen.held)
        try:
            yield hand
        finally:
            with anyio.move_on_after(LIFT_WITHIN, shield=True) as lifting:
                await hand.lift()
            if lifting.cancelled_caught:
                raise MachineError(f"[{self.vm.name}] QEMU did not lift the fingers within {LIFT_WITHIN} s")

    async def tap(self, x: float, y: float, count: int = 1) -> None:
        """Tap at (*x*, *y*); *count* 2 is a double tap."""
        async with self.hand() as hand:
            for nth in range(count):
                if nth:
                    await anyio.sleep(0.08)
                await hand.place((x, y))
                await anyio.sleep(0.05)
                await hand.lift()

    async def long_press(self, x: float, y: float, seconds: float = 1.0) -> None:
        """Hold a finger still at (*x*, *y*) for *seconds*."""
        async with self.hand() as hand:
            await hand.place((x, y))
            await anyio.sleep(seconds)

    async def swipe(self, start: Point, end: Point, seconds: float = 0.25, press: float = 0, rest: float = 0) -> None:
        """Move one finger from *start* to *end* in *seconds*, at an even speed.

        It lifts while it moves, so a list flings on. *rest* holds it still at the end first, so the list stays there.
        *press* holds it still at the start, to pick something up and drag it.
        """
        async with self.hand() as hand:
            (finger,) = await hand.place(start)
            await anyio.sleep(press)
            await hand.glide(lambda done: {finger: _between(start, end, done)}, seconds)
            await anyio.sleep(rest)

    async def pinch(
        self, center: Point, start: float, end: float, seconds: float = 0.4, angle: float = 0, turn: float = 0
    ) -> None:
        """Two fingers around *center* go from *start* pixels apart to *end*: a larger *end* zooms in.

        *angle* is the line between them at the start, in degrees from level. *turn* rotates it, clockwise.
        """

        def at(done: float) -> tuple[Point, Point]:
            radius = (start + (end - start) * done) / 2
            direction = math.radians(angle + turn * done)
            x, y = radius * math.cos(direction), radius * math.sin(direction)
            return (center[0] - x, center[1] - y), (center[0] + x, center[1] + y)

        async with self.hand() as hand:
            fingers = await hand.place(*at(0))
            await hand.glide(lambda done: dict(zip(fingers, at(done), strict=True)), seconds)

    async def tap_text(self, pattern: str | re.Pattern[str], timeout: float = 60) -> Text:
        """Wait for *pattern* on the screen, as OCR reads it, and tap its middle."""
        found = await self.vm.screen.wait(pattern, timeout)
        await self.tap(*found.center)
        return found


def _between(start: Point, end: Point, done: float) -> Point:
    return start[0] + (end[0] - start[0]) * done, start[1] + (end[1] - start[1]) * done
