"""What a guest's process offers the host beside its agent.

A backend fills in the ones it has when it launches a guest, and leaves
the rest `None`: UML's management console is a balloon, QEMU's monitor is
a balloon, the power switch and, with `vivarium.display`, a screen. krun
and a container offer none. `Machine` asks for a capability by name and
says which guest lacks it, so it never needs to know the backend.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

import anyio

from . import display
from .picture import Position

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from .display import InputEvent


class ControlError(RuntimeError):
    """A guest's control channel refused a request, or did not answer one."""


class Channel(Protocol):
    """One connection to a guest's process, which the capabilities share."""

    async def close(self) -> None: ...


class Balloon(Protocol):
    async def balloon(self, delta: int) -> None:
        """Move the guest's memory by *delta* bytes, never above what it booted with."""
        ...


class Power(Protocol):
    """The power switch of a guest that starts with its CPUs stopped."""

    async def run(self) -> None:
        """Start the CPUs, and from then on record why the guest stops."""
        ...

    async def shutdown_cause(self) -> str | None:
        """Why the guest's process ended, such as `guest-reset`, when it said so."""
        ...


class Framebuffer(Protocol):
    async def screendump(self, path: Path, png: bool = True) -> None: ...

    async def sendkey(self, keys: str) -> None: ...

    async def input(self, events: list[InputEvent], pointer: bool = False) -> None:
        """Send *events* as one report: to the pointer, or to the touchscreen or relative mouse."""
        ...


@dataclass(frozen=True)
class Touchscreen:
    device: Framebuffer
    down: dict[int, int] = field(default_factory=dict)
    """The slots with a finger on them, of every hand at once, and each finger's tracking ID."""
    lock: anyio.Lock = field(default_factory=anyio.Lock)
    """Held while a finger goes down or up: the first and the last one also say that the touch begins or ends."""
    ids: Iterator[int] = field(default_factory=lambda: itertools.cycle(range(display.TRACKING_IDS)))


@dataclass
class Held:
    """How the device is held, which every phase of the run shares until the guest boots again."""

    position: Position = Position.NORMAL


@dataclass(frozen=True)
class Screen:
    """The panel, and what reaches it. Its size stays when the device is turned."""

    device: Framebuffer
    width: int
    height: int
    pointer: bool
    touch: Touchscreen | None
    ocr: tuple[Path, Path] | None
    """tesseract and magick, when the guest's `vivarium.display` names them."""
    capture: tuple[str, ...] | None = None
    """The guest's command that takes the pictures, in place of *device*."""
    mouse: bool = False
    """A relative one, beside the pointer."""
    held: Held = field(default_factory=Held)


@dataclass(frozen=True)
class Controls:
    """One boot's capabilities. `channel` is the connection they share, closed once."""

    channel: Channel | None = None
    balloon: Balloon | None = None
    power: Power | None = None
    screen: Screen | None = None
