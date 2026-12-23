"""A guest's cable: delay, jitter, loss and rate on one network device (nixidae/nixidae#1691).

The one place that turns a link into tc commands. The boot unit of each
shaped device (modules/link.nix) and a phase's `Machine.link` both run
`vivarium-link`, so a link set at run time is the same link as one set
in Nix.

What leaves the device gets netem, with a tbf under it for the rate.
What arrives goes to an IFB device `ifb-n<nic>` with a pair of its own.
Not netem's own `rate`: its queue counts frames, not bytes, and a few
small frames fill it; measured, a ping under load was lost or waited 2.2 s.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from enum import StrEnum
from importlib import resources
from pathlib import Path
from typing import Any, Final

NETDEVS: Final = Path("/etc/vivarium/netdevs.json")
"""`vivarium.netdevs` of this guest, written by modules/link.nix."""

ETHERNET_HEADER: Final = 14

# Shared with modules/link-type.nix, which checks the same values at evaluation.
_UNITS: Final[dict[str, str]] = json.loads(resources.files("vivarium_agent").joinpath("link_units.json").read_text())


class Unit(StrEnum):
    """The kind of value a condition takes, as tc(8) spells it."""

    TIME = "time"
    PERCENT = "percent"
    SPEED = "speed"


PATTERNS: Final = {unit: re.compile(f"{_UNITS['number']}{_UNITS[unit]}") for unit in Unit}

CONDITIONS: Final = {"delay": Unit.TIME, "jitter": Unit.TIME, "loss": Unit.PERCENT, "rate": Unit.SPEED}


class LinkError(ValueError):
    """A link tc would refuse, or one this guest cannot apply."""


class Side(StrEnum):
    """A direction, as the device sees it."""

    SEND = "send"
    RECEIVE = "receive"


def _check(name: str, value: str | None) -> None:
    if value is not None and PATTERNS[CONDITIONS[name]].fullmatch(value) is None:
        raise LinkError(f"{name} {value!r} is not a {CONDITIONS[name]} as tc spells it, such as {_example(name)}")


def _example(name: str) -> str:
    return {"delay": "50ms", "jitter": "5ms", "loss": "1%", "rate": "20mbit"}[name]


@dataclass(frozen=True, slots=True)
class Direction:
    """The conditions of one direction; None is the link's value for both."""

    delay: str | None = None
    jitter: str | None = None
    loss: str | None = None
    rate: str | None = None

    def __post_init__(self) -> None:
        for name in CONDITIONS:
            _check(name, getattr(self, name))

    @property
    def shapes(self) -> bool:
        return any(getattr(self, name) is not None for name in CONDITIONS)


@dataclass(frozen=True, slots=True)
class Link:
    """``vivarium.uplink.link`` and ``vivarium.interfaces.<name>.link``, field for field.

    The top-level conditions apply in both directions; ``send`` and
    ``receive`` override them for one.
    """

    delay: str | None = None
    jitter: str | None = None
    loss: str | None = None
    rate: str | None = None
    send: Direction = field(default_factory=Direction)
    receive: Direction = field(default_factory=Direction)
    buffer: str = "100ms"
    """tbf's ``latency``: how long a frame may wait for ``rate``."""
    limit: int = 100000
    """The frames netem holds per direction while they wait out the delay."""

    def __post_init__(self) -> None:
        for name in CONDITIONS:
            _check(name, getattr(self, name))
        if PATTERNS[Unit.TIME].fullmatch(self.buffer) is None:
            raise LinkError(f"buffer {self.buffer!r} is not a time as tc spells it, such as 100ms")
        if self.limit < 1:
            raise LinkError(f"limit {self.limit} is not a positive number of frames")
        for side in Side:
            one = self.towards(side)
            if one.jitter is not None and one.delay is None:
                raise LinkError(f"a jitter needs a delay to vary, in the same direction: {side} has none")

    def towards(self, side: Side) -> Direction:
        """The conditions of *side*: its own, else the value for both."""
        own: Direction = getattr(self, side)
        return Direction(
            **{name: value if (value := getattr(own, name)) is not None else getattr(self, name) for name in CONDITIONS}
        )

    @property
    def shapes(self) -> bool:
        return any(self.towards(side).shapes for side in Side)

    def swapped(self) -> Link:
        """The same cable seen from its other end: what one end sends, the other receives."""
        return replace(self, send=self.receive, receive=self.send)

    # Any: JSON as Nix or a caller wrote it; every field is checked here.
    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Link:
        known = {one.name for one in fields(cls)}
        if unknown := set(data) - known:
            raise LinkError(f"a link has no {', '.join(sorted(unknown))}; it has {', '.join(sorted(known))}")
        sides = {side: _direction(data.get(side) or {}) for side in Side}
        rest = {name: value for name, value in data.items() if name not in sides and value is not None}
        return cls(**rest, **sides)

    def to_json(self) -> dict[str, Any]:  # Any: JSON values of several types
        return asdict(self)


# Any: JSON as Nix or a caller wrote it.
def _direction(data: Mapping[str, Any]) -> Direction:
    if unknown := set(data) - set(CONDITIONS):
        raise LinkError(f"a direction has no {', '.join(sorted(unknown))}; it has {', '.join(CONDITIONS)}")
    return Direction(**{name: value for name, value in data.items() if value is not None})


@dataclass(frozen=True, slots=True)
class Netdev:
    """One entry of `vivarium.netdevs`."""

    name: str
    nic: int
    mtu: int
    link: Link

    @property
    def ifb(self) -> str:
        """The device what arrives is redirected to, in the kernel's 15 characters."""
        return f"ifb-n{self.nic}"


def qdiscs(device: str, mtu: int, link: Link, side: Side) -> list[list[str]]:
    """The tc commands for *side* of *link* on what leaves *device*; none when it does nothing."""
    one = link.towards(side)
    if not one.shapes:
        return []
    netem = []
    if one.delay is not None:
        netem += ["delay", one.delay] + ([one.jitter] if one.jitter is not None else [])
    if one.loss is not None:
        netem += ["loss", one.loss]
    netem += ["limit", str(link.limit)]
    out = [["tc", "qdisc", "add", "dev", device, "root", "handle", "1:", "netem", *netem]]
    if one.rate is not None:
        # A burst of one frame, the Ethernet header included: tbf sends
        # nothing larger than its burst.
        burst = str(mtu + ETHERNET_HEADER)
        out.append(
            [
                "tc",
                "qdisc",
                "add",
                "dev",
                device,
                "parent",
                "1:1",
                "handle",
                "2:",
                "tbf",
                "rate",
                one.rate,
                "burst",
                burst,
                "latency",
                link.buffer,
            ]
        )
    return out


def clearing(dev: Netdev) -> list[list[str]]:
    """What removes every trace of a link from *dev*; each may fail on a device that has none."""
    return [
        ["tc", "qdisc", "del", "dev", dev.name, "ingress"],
        ["tc", "qdisc", "del", "dev", dev.name, "root"],
        ["ip", "link", "del", dev.ifb],
    ]


def applying(dev: Netdev, link: Link) -> list[list[str]]:
    """What puts *link* on *dev*, once `clearing` ran.

    `add` after a clear, never `replace`: netem's `replace` keeps
    arguments the new ones leave out, measured with `rate`.
    """
    arriving = qdiscs(dev.ifb, dev.mtu, link, Side.RECEIVE)
    out = qdiscs(dev.name, dev.mtu, link, Side.SEND)
    if arriving:
        out += [
            ["ip", "link", "add", dev.ifb, "mtu", str(dev.mtu), "type", "ifb"],
            ["ip", "link", "set", dev.ifb, "up"],
            *arriving,
            ["tc", "qdisc", "add", "dev", dev.name, "handle", "ffff:", "ingress"],
            [
                "tc",
                "filter",
                "add",
                "dev",
                dev.name,
                "parent",
                "ffff:",
                "matchall",
                "action",
                "mirred",
                "egress",
                "redirect",
                "dev",
                dev.ifb,
            ],
        ]
    return out


# Any: the file is JSON that Nix wrote.
def netdevs(data: Mapping[str, Any]) -> dict[str, Netdev]:
    """`/etc/vivarium/netdevs.json`, read."""
    return {
        name: Netdev(name=name, nic=one["nic"], mtu=one["mtu"], link=Link.from_json(one["link"]))
        for name, one in data.items()
    }


def _run(argv: list[str], *, check: bool) -> None:
    tool = shutil.which(argv[0])
    if tool is None:
        raise LinkError(f"{argv[0]} is not on PATH: iproute2 shapes the link")
    done = subprocess.run([tool, *argv[1:]], check=False, capture_output=True, text=True)
    if check and done.returncode != 0:
        raise LinkError(f"{' '.join(argv)}: {done.stderr.strip() or f'exit {done.returncode}'}")


def clear(dev: Netdev) -> None:
    for argv in clearing(dev):
        # A device with no link has no ingress qdisc, no root to delete
        # and no IFB device: each refusal is the state wanted.
        _run(argv, check=False)


def apply(dev: Netdev, link: Link) -> None:
    clear(dev)
    for argv in applying(dev, link):
        _run(argv, check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vivarium-link", description=__doc__.splitlines()[0])
    parser.add_argument("--netdevs", type=Path, default=NETDEVS, help="the guest's devices (default: %(default)s)")
    commands = parser.add_subparsers(dest="command", required=True)
    put = commands.add_parser("apply", help="put a link on a device: the declared one, or --link")
    put.add_argument("device")
    put.add_argument("--link", help="the link as JSON, in place of the one the device declares")
    off = commands.add_parser("clear", help="take every link off a device")
    off.add_argument("device")
    args = parser.parse_args(argv)
    try:
        devices = netdevs(json.loads(args.netdevs.read_text()))
        dev = devices.get(args.device)
        if dev is None:
            raise LinkError(f"no device {args.device!r} here; have {', '.join(sorted(devices)) or 'none'}")
        if args.command == "clear":
            clear(dev)
        else:
            apply(dev, dev.link if args.link is None else Link.from_json(json.loads(args.link)))
    except (LinkError, json.JSONDecodeError) as error:
        print(f"vivarium-link: {error}", file=sys.stderr)  # noqa: T201 -- a CLI's error
        return 1
    return 0
