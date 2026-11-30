"""`vivarium_runner.link.route`: which guest shapes a device, from the spec alone."""

from __future__ import annotations

import json
import shlex
from typing import cast

import pytest
from vivarium_agent.link import Direction, Link
from vivarium_runner.instances import instance_spec
from vivarium_runner.link import LinkControl, LinkRouteError, Route, route
from vivarium_runner.machine import Machine
from vivarium_runner.testing import machine_spec


def test_a_routed_guests_uplink_is_the_routers_port_seen_from_its_other_end() -> None:
    guest = machine_spec("a", kind="dinix", index=3, uplink_address="10.0.2.18", uplink_port="g3")
    assert route(guest, "vec0") == Route(at_router=True, device="g3")
    assert route(guest, "vec0").swapped


def test_a_nixos_guest_shapes_its_own_devices() -> None:
    assert route(machine_spec("c", kind="nixos"), "vec1") == Route(at_router=False, device="vec1")
    own_relay = machine_spec("d", kind="nixos")
    assert route(own_relay, "vec0") == Route(at_router=False, device="vec0")
    assert not route(own_relay, "vec0").swapped


def test_a_routed_guests_other_devices_stay_its_own() -> None:
    guest = machine_spec("a", kind="nixos", index=3, uplink_address="10.0.2.18", uplink_port="g3")
    assert route(guest, "vec1") == Route(at_router=False, device="vec1")


def test_a_guest_of_another_kind_cannot_shape_its_own_device() -> None:
    guest = machine_spec("a", kind="dinix", index=3, uplink_address="10.0.2.18", uplink_port="g3")
    with pytest.raises(LinkRouteError, match="dinix guest"):
        route(guest, "vec1")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Shaper:
    """What `LinkControl` uses of a `Machine`: the commands it runs."""

    def __init__(self) -> None:
        self.commands: list[str] = []
        self.said: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)

    async def succeed(self, command: str) -> None:
        self.commands.append(command)


def control(at_router: bool) -> tuple[LinkControl, Shaper]:
    shaper = Shaper()
    machine = cast("Machine", shaper)
    return LinkControl(guest=machine, device="vec0", shaper=machine, route=Route(at_router, "g3")), shaper


@pytest.mark.anyio
async def test_set_at_the_router_sends_what_the_guest_receives() -> None:
    link, shaper = control(at_router=True)
    await link.set(Link(send=Direction(rate="5mbit")))
    (command,) = shaper.commands
    assert command.startswith("vivarium-link apply g3 --link ")
    sent = json.loads(shlex.split(command)[-1])
    assert sent["receive"]["rate"] == "5mbit"
    assert sent["send"]["rate"] is None
    assert shaper.said == ['link vec0: {"send":{"delay":null,"jitter":null,"loss":null,"rate":"5mbit"}}']


@pytest.mark.anyio
async def test_set_on_its_own_device_keeps_the_directions() -> None:
    link, shaper = control(at_router=False)
    await link.set(Link(send=Direction(rate="5mbit")))
    assert json.loads(shlex.split(shaper.commands[0])[-1])["send"]["rate"] == "5mbit"


@pytest.mark.anyio
async def test_reset_applies_the_declared_link() -> None:
    link, shaper = control(at_router=True)
    await link.reset()
    assert shaper.commands == ["vivarium-link apply g3"]


def test_an_instance_shares_its_templates_port() -> None:
    template = machine_spec("worker", kind="nixos", index=3, uplink_address="10.0.2.18", uplink_port="g3")
    one = instance_spec(template, "w1", 7, {}, slot=0)
    assert one.uplink_port is None
    with pytest.raises(LinkRouteError, match="template's instance"):
        route(one, "vec0")
