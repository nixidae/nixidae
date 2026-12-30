"""The EDID of a screen: ``edid.py WIDTH HEIGHT PPI`` writes 128 bytes to stdout.

One timing at 60 Hz, the screen's own size. The physical size stands twice:
in whole centimetres, which Linux gives a compositor as the connector's size,
and in the timing in millimetres.
"""

from __future__ import annotations

import sys

MM_PER_INCH = 25.4
# Blanking of CVT reduced-blanking timings, which fits any width and height.
H_BLANK, H_FRONT, H_SYNC = 160, 48, 32
V_BLANK, V_FRONT, V_SYNC = 30, 3, 6
REFRESH = 60


def descriptor(kind: int, text: str) -> bytes:
    """A text descriptor: 13 characters, ended by a newline and padded with spaces."""
    return bytes([0, 0, 0, kind, 0]) + (text + "\n").encode().ljust(13)[:13]


def clock(width: int, height: int) -> int:
    """In units of 10 kHz."""
    return round((width + H_BLANK) * (height + V_BLANK) * REFRESH / 10_000)


def timing(width: int, height: int, width_mm: int, height_mm: int) -> bytes:
    return clock(width, height).to_bytes(2, "little") + bytes(
        [
            width & 0xFF,
            H_BLANK & 0xFF,
            width >> 8 << 4 | H_BLANK >> 8,
            height & 0xFF,
            V_BLANK & 0xFF,
            height >> 8 << 4 | V_BLANK >> 8,
            H_FRONT & 0xFF,
            H_SYNC & 0xFF,
            (V_FRONT & 0xF) << 4 | V_SYNC & 0xF,
            H_FRONT >> 8 << 6 | H_SYNC >> 8 << 4 | V_FRONT >> 4 << 2 | V_SYNC >> 4,
            width_mm & 0xFF,
            height_mm & 0xFF,
            width_mm >> 8 << 4 | height_mm >> 8,
            0,
            0,
            0x1A,  # Digital separate sync, horizontal positive.
        ]
    )


def edid(width: int, height: int, ppi: float) -> bytes:
    width_mm, height_mm = (round(pixels / ppi * MM_PER_INCH) for pixels in (width, height))
    if not (
        width < 4096
        and height < 4096
        and 0 < width_mm < 4096
        and 0 < height_mm < 4096
        and clock(width, height) < 1 << 16
    ):
        raise SystemExit(f"an EDID cannot say {width}x{height} at {ppi} ppi ({width_mm}x{height_mm} mm)")
    letters = [ord(letter) - ord("A") + 1 for letter in "VIV"]
    block = (
        bytes([0, *[0xFF] * 6, 0])
        + (letters[0] << 10 | letters[1] << 5 | letters[2]).to_bytes(2, "big")
        + bytes([1, 0, 0, 0, 0, 0, 1, 36])  # Product 1, no serial, week 1 of 2026.
        + bytes([1, 4])  # EDID 1.4.
        + bytes([0xA0, min(255, max(1, round(width_mm / 10))), min(255, max(1, round(height_mm / 10))), 120, 0x06])
        + bytes.fromhex("ee91a3544c99260f5054")  # sRGB.
        + bytes(3)
        + bytes([1, 1] * 8)
        + timing(width, height, width_mm, height_mm)
        + descriptor(0xFC, "vivarium")
        + (bytes([0, 0, 0, 0x10, 0]) + bytes(13)) * 2  # No more descriptors.
        + bytes(1)
    )
    return block + bytes([-sum(block) & 0xFF])


if __name__ == "__main__":
    wide, high, dense = sys.argv[1:]
    sys.stdout.buffer.write(edid(int(wide), int(high), float(dense)))
