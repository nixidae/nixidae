"""A smaller picture of a guest's screen, and the way back from its pixels to the screen's.

An agent sees a picture and answers with coordinates in it. :class:`View` says which part of the screen the picture
shows and how large, so those coordinates reach the right pixel.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass
from typing import Self

type Region = tuple[int, int, int, int]
"""Left, top, width and height, in screen pixels."""

_PPM = re.compile(rb"P6\s+(\d{1,5})\s+(\d{1,5})\s+255\s")
_VIEW = re.compile(r"(\d+)x(\d+)\+(\d+)\+(\d+)@(\d+)x(\d+)")


@dataclass(frozen=True, slots=True)
class View:
    """The part of a screen that a picture shows, and the picture's size.

    ``str`` gives it as ``1080x2340+0+0@591x1280``: the part's size and place on the screen, then the picture's size.
    :meth:`parse` reads that, so an agent can hand it back.
    """

    left: int
    top: int
    width: int
    height: int
    shown_width: int
    shown_height: int

    @classmethod
    def of(
        cls,
        size: tuple[int, int],
        scale: float | None = None,
        max_edge: int | None = None,
        region: Region | None = None,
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
        return cls(left, top, width, height, max(1, round(width * scale)), max(1, round(height * scale)))

    @classmethod
    def parse(cls, text: str) -> Self:
        if (match := _VIEW.fullmatch(text)) is None:
            raise ValueError(f"{text!r} is not a view such as 1080x2340+0+0@591x1280")
        width, height, left, top, shown_width, shown_height = map(int, match.groups())
        return cls(left, top, width, height, shown_width, shown_height)

    def __str__(self) -> str:
        return f"{self.width}x{self.height}+{self.left}+{self.top}@{self.shown_width}x{self.shown_height}"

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


def checked(ppm: bytes, size: tuple[int, int]) -> bytes:
    """A PPM the guest made, once it is a picture of a screen of *size*: rewritten, so nothing but its pixels stays."""
    header = _PPM.match(ppm)
    if header is None:
        raise ValueError(f"not a binary PPM of 8 bits: {ppm[:16]!r}")
    width, height = int(header[1]), int(header[2])
    if (width, height) != size:
        raise ValueError(f"a picture of {width}x{height}, and the screen is {size[0]}x{size[1]}")
    pixels = ppm[header.end() :]
    if len(pixels) != width * height * 3:
        raise ValueError(f"{len(pixels)} bytes of pixels for {width}x{height}")
    return b"P6\n%d %d\n255\n" % size + pixels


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
