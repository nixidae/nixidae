"""A battery that the test fills, empties and charges: what UPower tells a desktop, after each call.

The negative: a guest with no battery refuses.
"""

from __future__ import annotations

import json
import re

from vivarium_runner import Machine, MachineError, Machines

CHARGING, DISCHARGING, FULL, PENDING = 1, 2, 4, 5
"""UPower's `State`."""
SHOWN = "/org/freedesktop/UPower/devices/DisplayDevice"
"""The one battery that a desktop shows."""


async def prop(phone: Machine, path: str, interface: str, name: str) -> object:
    said = await phone.succeed(f"busctl --json=short get-property org.freedesktop.UPower {path} {interface} {name}")
    return json.loads(said.stdout)["data"]


async def shows(phone: Machine, percent: int, state: int, on_battery: bool) -> None:
    async def now() -> tuple[object, object, object]:
        return (
            await prop(phone, SHOWN, "org.freedesktop.UPower.Device", "Percentage"),
            await prop(phone, SHOWN, "org.freedesktop.UPower.Device", "State"),
            await prop(phone, "/org/freedesktop/UPower", "org.freedesktop.UPower", "OnBattery"),
        )

    wanted = (percent, state, on_battery)

    async def check() -> bool | None:
        return await now() == wanted or None

    async def evidence() -> str:
        return f"UPower says {await now()}"

    # Under UPower's own poll of 30 s or more: only the kernel's event is this fast.
    await phone.until(f"UPower says {wanted}", check, 10, 0.2, evidence)
    print(f"[test] UPower says {percent} percent, state {state}, on battery: {on_battery}")


async def test(vms: Machines) -> None:
    phone, still = vms.phone, vms.still
    await phone.units.start("upower.service", wait=60)

    await shows(phone, 80, DISCHARGING, True)
    await phone.battery.level(15)
    await shows(phone, 15, DISCHARGING, True)
    await phone.battery.plug("usb")
    await shows(phone, 15, CHARGING, False)
    await phone.battery.level(100)
    await shows(phone, 100, FULL, False)
    await phone.battery.unplug()
    await shows(phone, 100, DISCHARGING, True)
    await phone.battery.level(60)
    await phone.battery.plug("ac", charging=False)
    await shows(phone, 60, PENDING, False)

    try:
        await still.battery.level(5)
    except MachineError as error:
        if not re.search(r"vivarium\.sensors\.battery", str(error)):
            raise
    else:
        raise AssertionError("a guest with no battery was drained")
    print("[test] a guest with no battery refuses, and names the option")
