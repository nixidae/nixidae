"""A guest's cable, changed while the run goes: `Machine.link` (nixidae/nixidae#1691).

The guest program `vivarium-link` (vivarium_agent/link.py) makes the tc
commands, at boot and here alike. This module decides only which guest
shapes a device, and from which end.
"""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING

from vivarium_agent.link import Link

if TYPE_CHECKING:
    from .machine import Machine
    from .machine_spec import MachineSpec

UPLINK = "vec0"


class LinkRouteError(ValueError):
    """A device no guest of the run can shape."""


@dataclass(frozen=True, slots=True)
class Route:
    """Where a guest's device is shaped."""

    at_router: bool
    """The router shapes it: the guest's uplink behind the router."""
    device: str
    """The device that carries the link, in the guest that shapes it."""

    @property
    def swapped(self) -> bool:
        """The router sees the cable from its other end."""
        return self.at_router


def route(spec: MachineSpec, device: str) -> Route:
    """Where *spec*'s *device* is shaped; pure, from the spec alone."""
    if device == UPLINK and spec.uplink_address is not None and not spec.router:
        if spec.uplink_port is None:
            raise LinkRouteError(
                f"{spec.name} is a template's instance: every instance shares one port on the router, "
                "so its uplink takes no link of its own"
            )
        return Route(at_router=True, device=spec.uplink_port)
    if spec.kind != "nixos":
        raise LinkRouteError(
            f"{spec.name} is a {spec.kind} guest, which cannot shape its own device; "
            "only the uplink of a guest behind the router takes a link"
        )
    return Route(at_router=False, device=device)


@dataclass(frozen=True, slots=True)
class LinkControl:
    """One device's cable: :meth:`Machine.link <vivarium_runner.Machine.link>`.

    A change lasts until the next :meth:`set` or :meth:`reset`, or until the device
    goes away; a device that comes back gets the link Nix declares.
    """

    guest: Machine
    device: str
    shaper: Machine
    route: Route

    async def set(self, link: Link) -> None:
        """Make *link* the whole cable, in place of what it was.

        Frames queued in the old link are dropped as the new one starts.
        """
        seen = link.swapped() if self.route.swapped else link
        self.guest.say(f"link {self.device}: {_describe(link)}")
        await self._apply(f"--link {shlex.quote(json.dumps(seen.to_json()))}")

    async def reset(self) -> None:
        """Put back the link Nix declares for this device."""
        self.guest.say(f"link {self.device}: as declared")
        await self._apply("")

    async def _apply(self, rest: str) -> None:
        await self.shaper.succeed(f"vivarium-link apply {shlex.quote(self.route.device)} {rest}".rstrip())


def _describe(link: Link) -> str:
    """*link* in one line, only what differs from no link."""
    plain = Link().to_json()
    data = {name: value for name, value in link.to_json().items() if value != plain[name]}
    return json.dumps(data, separators=(",", ":")) if data else "none"
