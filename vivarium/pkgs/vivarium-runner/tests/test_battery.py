"""What `vm.battery` writes to the kernel's test battery."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from vivarium_runner import Battery, MachineError
from vivarium_runner.guest.battery import PARAMETERS, STATUS

if TYPE_CHECKING:
    from vivarium_runner import Machine

pytestmark = pytest.mark.anyio


class FakeFiles:
    def __init__(self, **values: str) -> None:
        self.values = {f"{PARAMETERS}/{name}": value for name, value in values.items()}
        if values:
            self.values[STATUS] = values["battery_status"].capitalize()

    async def exists(self, path: str) -> bool:
        return path in self.values

    async def read_text(self, path: str) -> str:
        return f"{self.values[path]}\n"

    async def write_kernel(self, path: str, value: str) -> None:
        self.values[path] = value
        if path.endswith("/battery_status"):
            self.values[STATUS] = value.replace("-", " ").capitalize()

    def get(self, name: str) -> str:
        return self.values[f"{PARAMETERS}/{name}"]


def phone(files: FakeFiles) -> Battery:
    return Battery(cast("Machine", SimpleNamespace(name="a", files=files, spec=SimpleNamespace(backend="uml"))))


def unplugged(percent: int = 80) -> FakeFiles:
    return FakeFiles(battery_capacity=str(percent), battery_status="discharging", usb_online="off", ac_online="off")


async def test_a_charger_charges_until_the_battery_is_full() -> None:
    files = unplugged()
    battery = phone(files)
    await battery.plug()
    assert (files.get("usb_online"), files.get("ac_online"), files.get("battery_status")) == ("on", "off", "charging")
    assert int(files.get("battery_current")) > 0
    await battery.level(100)
    assert (files.get("battery_status"), files.get("battery_current")) == ("full", "0")
    await battery.level(99)
    assert files.get("battery_status") == "charging"
    await battery.plug("ac")
    await battery.unplug()
    assert (files.get("usb_online"), files.get("ac_online"), files.get("battery_status")) == (
        "off",
        "off",
        "discharging",
    )


async def test_a_full_battery_does_not_charge() -> None:
    files = unplugged(100)
    await phone(files).plug("ac")
    assert files.get("battery_status") == "full"


async def test_a_charger_that_gives_nothing() -> None:
    files = unplugged()
    battery = phone(files)
    await battery.plug(charging=False)
    await battery.level(100)
    assert (files.get("usb_online"), files.get("battery_status")) == ("on", "not-charging")


@pytest.mark.parametrize("percent", [-1, 101])
async def test_a_level_that_no_battery_has_is_refused(percent: int) -> None:
    files = unplugged()
    with pytest.raises(ValueError, match="0 to 100"):
        await phone(files).level(percent)
    assert files.get("battery_capacity") == "80"


async def test_a_guest_without_a_battery_names_the_option() -> None:
    with pytest.raises(MachineError, match=r"vivarium\.sensors\.battery.*this guest is uml"):
        await phone(FakeFiles()).level(5)
