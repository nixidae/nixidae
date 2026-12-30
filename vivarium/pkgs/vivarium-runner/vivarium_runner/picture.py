"""A smaller picture of a guest's screen, and the way back from its pixels to the screen's.

An agent sees a picture and answers with coordinates in it. :class:`View` says which part of the screen the picture
shows and how large, so those coordinates reach the right pixel.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

type Region = tuple[int, int, int, int]
"""Left, top, width and height, in screen pixels."""

_PPM = re.compile(rb"P6\s+(\d{1,5})\s+(\d{1,5})\s+255\s")
_VIEW = re.compile(
    r"""
    (\d+)x(\d+)\+(\d+)\+(\d+)  # the part's width and height, then its left and top
    @(\d+)x(\d+)                 # the picture's width and height
    (?::([a-z-]+))?              # the position, when it is not normal
    """,
    re.VERBOSE,
)
"""``1080x2340+0+0@591x1280`` and ``2340x1080+0+0@1280x591:left-up``, and not ``1080x2340@591x1280``."""


class Position(StrEnum):
    """How a device is held. The names are ``iio-sensor-proxy``'s: each says which edge of the panel is up."""

    NORMAL = "normal"
    LEFT_UP = "left-up"
    RIGHT_UP = "right-up"
    BOTTOM_UP = "bottom-up"

    @property
    def clockwise(self) -> int:
        """Degrees to turn the panel's picture by, to have what a person who holds the device so sees."""
        return _CLOCKWISE[self]

    def seen(self, panel: tuple[int, int]) -> tuple[int, int]:
        """The width and height that person sees of a panel of size *panel*."""
        return panel[::-1] if self in (Position.LEFT_UP, Position.RIGHT_UP) else panel

    def on_panel(self, point: tuple[float, float], panel: tuple[int, int]) -> tuple[float, float]:
        """The pixel of the panel where that person sees *point*. One off the screen is an error."""
        if self is Position.NORMAL:
            return point
        x, y = point
        width, height = self.seen(panel)
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError(f"({x}, {y}) is off a screen of {width}x{height}")
        # A fraction past the middle of the last pixel is still on the screen, so none of these is under zero.
        right, bottom = max(0, width - 1 - x), max(0, height - 1 - y)
        match self:
            case Position.LEFT_UP:
                return y, right
            case Position.RIGHT_UP:
                return bottom, x
            case Position.BOTTOM_UP:
                return right, bottom


_CLOCKWISE = {Position.NORMAL: 0, Position.LEFT_UP: 90, Position.BOTTOM_UP: 180, Position.RIGHT_UP: 270}


@dataclass(frozen=True, slots=True)
class View:
    """The part of a screen that a picture shows, and the picture's size.

    ``str`` gives it as ``1080x2340+0+0@591x1280``: the part's size and place on the screen, then the picture's size.
    With the device turned it also says how: ``2340x1080+0+0@1280x591:left-up``. :meth:`parse` reads that, so an agent
    can hand it back.
    """

    left: int
    top: int
    width: int
    height: int
    shown_width: int
    shown_height: int
    turn: Position = Position.NORMAL
    """How the device was held."""

    @classmethod
    def of(
        cls,
        size: tuple[int, int],
        scale: float | None = None,
        max_edge: int | None = None,
        region: Region | None = None,
        turn: Position = Position.NORMAL,
    ) -> Self:
        """*region* of a screen of *size*, all of it by default, at *scale*, or so that no edge is over *max_edge*."""
        left, top, width, height = region or (0, 0, *size)
        if min(left, top) < 0 or min(width, height) < 1 or left + width > size[0] or top + height > size[1]:
            raise ValueError(f"{region} is not a part of a screen of {size[0]}x{size[1]}")
        if scale is not None and max_edge is not None:
            raise ValueError("give scale or max_edge, not both")
        if scale is None:
            scale = 1 if max_edge is None else min(1, max_edge / max(width, height))
        if scale <= 0:
            raise ValueError(f"a picture at scale {scale} shows nothing")
        return cls(left, top, width, height, max(1, round(width * scale)), max(1, round(height * scale)), turn)

    @classmethod
    def parse(cls, text: str) -> Self:
        if (match := _VIEW.fullmatch(text)) is None:
            raise ValueError(f"{text!r} is not a view such as 1080x2340+0+0@591x1280")
        width, height, left, top, shown_width, shown_height = map(int, match.groups()[:6])
        turn = Position(match[7] or Position.NORMAL)
        return cls(left, top, width, height, shown_width, shown_height, turn)

    def __str__(self) -> str:
        told = f"{self.width}x{self.height}+{self.left}+{self.top}@{self.shown_width}x{self.shown_height}"
        return told if self.turn is Position.NORMAL else f"{told}:{self.turn}"

    def at(self, x: float, y: float) -> tuple[int, int]:
        """The screen's pixel under the picture's pixel (*x*, *y*). One outside the picture is an error."""
        if not (0 <= x < self.shown_width and 0 <= y < self.shown_height):
            raise ValueError(f"({x}, {y}) is outside a picture of {self.shown_width}x{self.shown_height}")
        # The middle of the picture's pixel, which covers several of the screen's.
        # A fraction of the last one would reach past the edge.
        return (
            self.left + min(self.width - 1, int((x + 0.5) * self.width / self.shown_width)),
            self.top + min(self.height - 1, int((y + 0.5) * self.height / self.shown_height)),
        )

    @property
    def resample(self) -> tuple[str, ...]:
        """ImageMagick's arguments that make this picture of a picture of the whole screen."""
        crop = f"{self.width}x{self.height}+{self.left}+{self.top}"
        return "-crop", crop, "+repage", "-resize", f"{self.shown_width}x{self.shown_height}!"


def checked(ppm: bytes, *sizes: tuple[int, int]) -> tuple[bytes, tuple[int, int]]:
    """A PPM the guest made, and its size, once that is one of *sizes*: rewritten, so nothing but its pixels stays."""
    header = _PPM.match(ppm)
    if header is None:
        raise ValueError(f"not a binary PPM of 8 bits: {ppm[:16]!r}")
    width, height = size = int(header[1]), int(header[2])
    if size not in sizes:
        turned = "; `vm.screen.turn` says which way a desktop turned" if size[::-1] in sizes else ""
        raise ValueError(f"a picture of {width}x{height}, and the screen is {sizes[0][0]}x{sizes[0][1]}{turned}")
    pixels = ppm[header.end() :]
    if len(pixels) != width * height * 3:
        raise ValueError(f"{len(pixels)} bytes of pixels for {width}x{height}")
    return b"P6\n%d %d\n255\n" % size + pixels, size


def png(ppm: bytes) -> bytes:
    """A binary PPM of 8 bits as PNG: nixos-test's ``imagemagick_light`` has no PNG codec."""
    fields = ppm[:64].split(maxsplit=4)
    if len(fields) < 4 or fields[0] != b"P6" or fields[3][:3] != b"255":
        raise ValueError(f"not a binary PPM of 8 bits: {ppm[:16]!r}")
    width, height = int(fields[1]), int(fields[2])
    stride = width * 3
    pixels = memoryview(ppm)[-stride * height :]
    # A zero before each row: PNG's filter "none".
    rows = b"".join(part for row in range(height) for part in (b"\0", pixels[row * stride : (row + 1) * stride]))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunks = ((b"IHDR", header), (b"IDAT", zlib.compress(rows)), (b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data)) for kind, data in chunks
    )
