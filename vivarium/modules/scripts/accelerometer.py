"""An accelerometer in the guest: a HID sensor through /dev/uhid, which the kernel's own drivers read as a tablet's.

It reports the acceleration that the file argv[1] holds, as "x y z" in g. No file is a device that stands upright.
"""

from __future__ import annotations

import os
import select
import struct
import sys
from pathlib import Path
from typing import Final

EVERY: Final = 0.05
"""Seconds between two reports."""
UPRIGHT: Final = "0 -1 0"

# linux/uhid.h, enum uhid_event_type.
GET_REPORT, GET_REPORT_REPLY, CREATE2, INPUT2, SET_REPORT, SET_REPORT_REPLY = 9, 10, 11, 12, 13, 14
EVENT_SIZE: Final = 4380
FEATURE: Final = 0
BUS_USB: Final = 3

# HID Usage Tables 1.5, chapter 18. The feature report is what hid-sensor-hub asks of every sensor, and the input
# report has three signed 16-bit axes in hundredths of a g.
DESCRIPTOR: Final = bytes.fromhex(
    "0520 0973 a100 8501"  # Sensor page, Accelerometer 3D, a physical collection, report 1
    "0a1603 1500 2505 7508 9501 a102 0a4008 0a4108 0a4208 0a4308 0a4408 0a4508 b100 c0"  # reporting state
    "0a1903 1500 2505 7508 9501 a102 0a5008 0a5108 0a5208 0a5308 0a5408 0a5508 b100 c0"  # power state
    "0a0e03 1500 27ffffffff 7520 9501 5500 b102"  # report interval, in ms
    "0a5214 1500 26ff7f 7510 9501 550e b102"  # sensitivity
    "0a5304 160180 26ff7f 7510 9501 550e 8102"  # x
    "0a5404 160180 26ff7f 7510 9501 550e 8102"  # y
    "0a5504 160180 26ff7f 7510 9501 550e 8102"  # z
    "c0"
)


def report(held: Path) -> bytes:
    try:
        axes = held.read_text().split()
    except FileNotFoundError:
        axes = UPRIGHT.split()
    return b"\x01" + struct.pack("<3h", *(round(float(axis) * 100) for axis in axes))


def main() -> None:
    held = Path(sys.argv[1])
    # Report 1: all events, full power, 100 ms, no sensitivity. The kernel changes it with SET_REPORT.
    feature = struct.pack("<BBBIH", 1, 1, 1, 100, 0)
    device = os.open("/dev/uhid", os.O_RDWR)
    about = struct.pack(
        "<I128s64s64sHHIIII", CREATE2, b"Vivarium accelerometer", b"", b"", len(DESCRIPTOR), BUS_USB, 0x1234, 1, 1, 0
    )
    os.write(device, about + DESCRIPTOR.ljust(4096, b"\0"))
    while True:
        if select.select([device], [], [], EVERY)[0]:
            event = os.read(device, EVENT_SIZE)
            (kind,) = struct.unpack_from("<I", event)
            if kind == GET_REPORT:
                request, _, of = struct.unpack_from("<IBB", event, 4)
                data = feature if of == FEATURE else report(held)
                os.write(device, struct.pack("<IIHH", GET_REPORT_REPLY, request, 0, len(data)) + data)
            elif kind == SET_REPORT:
                request, _, _, size = struct.unpack_from("<IBBH", event, 4)
                feature = event[12 : 12 + size]
                os.write(device, struct.pack("<IIH", SET_REPORT_REPLY, request, 0))
        data = report(held)
        os.write(device, struct.pack("<IH", INPUT2, len(data)) + data)


main()
