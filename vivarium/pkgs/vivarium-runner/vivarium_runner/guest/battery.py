"""``vm.battery``: how full the guest's battery is, and what charges it."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from ..errors import MachineError

if TYPE_CHECKING:
    from ..machine import Machine

# The kernel's test_power, which modules/sensors.nix loads. A write to one tells the guest that its power changed.
PARAMETERS: Final = "/sys/module/test_power/parameters"
STATUS: Final = "/sys/class/power_supply/test_battery/status"
FULL: Final = 100


class Charger(StrEnum):
    """What the guest is plugged into. The value names the driver's parameter."""

    USB = "usb"
    MAINS = "ac"


class Charge(StrEnum):
    """What the battery does, as the kernel names it."""

    CHARGING = "charging"
    DISCHARGING = "discharging"
    NOT_CHARGING = "not-charging"
    FULL = "full"


# UPower calls a battery with a negative current discharging, whatever its status.
CURRENT: Final = {Charge.CHARGING: 1600, Charge.DISCHARGING: -1600, Charge.NOT_CHARGING: 0, Charge.FULL: 0}


@dataclass(frozen=True, slots=True)
class Battery:
    """The guest's battery: ``vm.battery``. A QEMU guest with ``vivarium.sensors.battery`` has it.

    It starts at 80 percent, with nothing plugged in, and stays at a level until the next call::

        await vm.battery.level(15)
        await vm.battery.plug("usb")

    The kernel tells the guest at each call, and UPower tells the desktop.
    """

    vm: Machine

    async def level(self, percent: int) -> None:
        """Fill the battery to *percent*. A battery that charges is full at 100, and charges below it."""
        if not 0 <= percent <= FULL:
            raise ValueError(f"a battery holds 0 to {FULL} percent, not {percent}")
        # The driver's own battery_status parameter reads back as another one's words.
        now = (await self._read(STATUS)).lower()
        await self._set("battery_capacity", str(percent))
        if now in (Charge.CHARGING, Charge.FULL):
            await self._status(Charge.FULL if percent == FULL else Charge.CHARGING)

    async def plug(self, charger: Charger | str = Charger.USB, charging: bool = True) -> None:
        """Plug a *charger* in: ``usb`` or ``ac``. Without *charging*, the battery takes nothing from it.

        A second charger does not take the place of the first: :meth:`unplug` takes all of them out.
        """
        kind = Charger(charger)
        full = await self._read(f"{PARAMETERS}/battery_capacity") == str(FULL)
        await self._set(f"{kind}_online", "on")
        await self._status((Charge.FULL if full else Charge.CHARGING) if charging else Charge.NOT_CHARGING)

    async def unplug(self) -> None:
        """Take every charger out, so that the battery is used."""
        await self._read(STATUS)
        for kind in Charger:
            await self._set(f"{kind}_online", "off")
        await self._status(Charge.DISCHARGING)

    async def _status(self, status: Charge) -> None:
        await self._set("battery_current", str(CURRENT[status]))
        await self._set("battery_status", status)

    async def _read(self, path: str) -> str:
        if not await self.vm.files.exists(path):
            raise MachineError(
                f"[{self.vm.name}] has no battery: set `vivarium.sensors.battery`, "
                f'which needs `vivarium.backend = "qemu"` (this guest is {self.vm.spec.backend})'
            )
        return (await self.vm.files.read_text(path)).strip()

    async def _set(self, name: str, value: str) -> None:
        await self.vm.files.write_kernel(f"{PARAMETERS}/{name}", value)
