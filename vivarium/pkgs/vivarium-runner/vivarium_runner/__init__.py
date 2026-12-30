"""Run NixOS systems as guests and drive them from Python.

The mechanism under `vivarium`: guests on four backends (User-Mode
Linux, QEMU, libkrun and crun), their networks and forwards, and the agent a test
talks to. A phase script is a coroutine over :class:`Machines`.
"""

from __future__ import annotations

from vivarium_agent.channel import (
    AddressInfo,
    DeviceInfo,
    FileInfo,
    FileKind,
    HttpAnswer,
    MountInfo,
    ProcessInfo,
    SystemState,
    UnitInfo,
    UnixSocketInfo,
)
from vivarium_agent.link import Direction, Link, LinkError

from .display import Button
from .errors import GuestTimeout, MachineError
from .forward import ForwardError
from .guest import (
    Battery,
    Charger,
    Files,
    Finger,
    Hand,
    Memory,
    Motion,
    Mouse,
    Net,
    Nexthop,
    PingInfo,
    Pressure,
    Proc,
    RouteInfo,
    Screen,
    Shot,
    Stall,
    Touch,
    Units,
)
from .link import LinkControl
from .machine import Machine
from .machine_spec import Interface, LaunchSpec, MachineSpec, Systems
from .machines import Exports, Issuer, Machines, RunContext, Trust, Unneeded
from .net import Lan, SegmentError
from .picture import Position, View

__all__ = [
    "AddressInfo",
    "Battery",
    "Button",
    "Charger",
    "DeviceInfo",
    "Direction",
    "Exports",
    "FileInfo",
    "FileKind",
    "Files",
    "Finger",
    "ForwardError",
    "GuestTimeout",
    "Hand",
    "HttpAnswer",
    "Interface",
    "Issuer",
    "Lan",
    "LaunchSpec",
    "Link",
    "LinkControl",
    "LinkError",
    "Machine",
    "MachineError",
    "MachineSpec",
    "Machines",
    "Memory",
    "Motion",
    "MountInfo",
    "Mouse",
    "Net",
    "Nexthop",
    "PingInfo",
    "Position",
    "Pressure",
    "Proc",
    "ProcessInfo",
    "RouteInfo",
    "RunContext",
    "Screen",
    "SegmentError",
    "Shot",
    "Stall",
    "SystemState",
    "Systems",
    "Touch",
    "Trust",
    "UnitInfo",
    "Units",
    "UnixSocketInfo",
    "Unneeded",
    "View",
]
