"""A sensor in the guest: a HID sensor through /dev/uhid, which the kernel's own drivers read as a tablet's.

argv[1] is its name in SENSORS, and argv[2] the file that holds what it measures. With no file it measures its
sensor's `rest`.
"""

from __future__ import annotations

import os
import select
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

EVERY: Final = 0.05
"""Seconds between two reports."""

# linux/uhid.h, enum uhid_event_type.
GET_REPORT, GET_REPORT_REPLY, CREATE2, INPUT2, SET_REPORT, SET_REPORT_REPLY = 9, 10, 11, 12, 13, 14
EVENT_SIZE: Final = 4380
FEATURE: Final = 0
BUS_USB: Final = 3

# HID Usage Tables 1.5, chapter 18. The feature report, which hid-sensor-hub asks of every sensor.
FEATURES: Final = (
    "0a1603 1500 2505 7508 9501 a102 0a4008 0a4108 0a4208 0a4308 0a4408 0a4508 b100 c0"  # reporting state
    "0a1903 1500 2505 7508 9501 a102 0a5008 0a5108 0a5208 0a5308 0a5408 0a5508 b100 c0"  # power state
    "0a0e03 1500 27ffffffff 7520 9501 5500 b102"  # report interval, in ms
    "0a5214 1500 26ff7f 7510 9501 550e b102"  # sensitivity
)


@dataclass(frozen=True)
class Sensor:
    name: bytes
    usage: str
    """Its usage on the Sensor page, as the descriptor holds it."""
    inputs: str
    """The descriptor of its input report: signed 16-bit fields."""
    rest: str
    """What it measures until a test says otherwise."""
    steps: int
    """Steps of a field in one unit of the file."""

    def descriptor(self) -> bytes:
        """The Sensor page, the sensor, a physical collection with report 1, and its end."""
        return bytes.fromhex(f"0520 {self.usage} a100 8501 {FEATURES} {self.inputs} c0")

    def report(self, held: Path) -> bytes:
        try:
            values = held.read_text().split()
        except FileNotFoundError:
            values = self.rest.split()
        return b"\x01" + struct.pack(f"<{len(values)}h", *(round(float(value) * self.steps) for value in values))


SENSORS: Final = {
    # x, y and z in g. No file is a device that stands upright.
    "accelerometer": Sensor(
        name=b"Vivarium accelerometer",
        usage="0973",
        inputs="0a5304 160180 26ff7f 7510 9501 550e 8102"
        "0a5404 160180 26ff7f 7510 9501 550e 8102"
        "0a5504 160180 26ff7f 7510 9501 550e 8102",
        rest="0 -1 0",
        steps=100,
    ),
    # Human Presence, not Human Proximity Range: the kernel names the first in_proximity0_raw, and the second
    # in_proximity1_raw, which iio-sensor-proxy does not read.
    "proximity": Sensor(
        name=b"Vivarium proximity",
        usage="0911",
        inputs="0ab104 1500 26ff7f 7510 9501 5500 8102",
        rest="0",
        steps=1,
    ),
}


def main() -> None:
    sensor, held = SENSORS[sys.argv[1]], Path(sys.argv[2])
    descriptor = sensor.descriptor()
    # Report 1: all events, full power, 100 ms, no sensitivity. The kernel changes it with SET_REPORT.
    feature = struct.pack("<BBBIH", 1, 1, 1, 100, 0)
    device = os.open("/dev/uhid", os.O_RDWR)
    about = struct.pack("<I128s64s64sHHIIII", CREATE2, sensor.name, b"", b"", len(descriptor), BUS_USB, 0x1234, 1, 1, 0)
    os.write(device, about + descriptor.ljust(4096, b"\0"))
    while True:
        if select.select([device], [], [], EVERY)[0]:
            event = os.read(device, EVENT_SIZE)
            (kind,) = struct.unpack_from("<I", event)
            if kind == GET_REPORT:
                request, _, of = struct.unpack_from("<IBB", event, 4)
                data = feature if of == FEATURE else sensor.report(held)
                os.write(device, struct.pack("<IIHH", GET_REPORT_REPLY, request, 0, len(data)) + data)
            elif kind == SET_REPORT:
                request, _, _, size = struct.unpack_from("<IBBH", event, 4)
                feature = event[12 : 12 + size]
                os.write(device, struct.pack("<IIH", SET_REPORT_REPLY, request, 0))
        data = sensor.report(held)
        os.write(device, struct.pack("<IH", INPUT2, len(data)) + data)


main()
