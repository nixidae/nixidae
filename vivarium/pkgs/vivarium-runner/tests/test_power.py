"""`Machine.reboot` and `Machine.power_off`: how each ends, without a guest."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from vivarium_runner import Machine, report
from vivarium_runner.backends.qemu import Qemu
from vivarium_runner.backends.uml import Uml
from vivarium_runner.consolelines import ConsoleLines
from vivarium_runner.machine import MachineError


class Powered(Machine):
    """A machine whose agent takes a request, then has *then* happen to the guest."""

    def __init__(self, then: Callable[[Powered], None], *, backend: Any = Qemu, reply: Exception | None = None) -> None:
        self.recorder = report.Report()
        self._console = ConsoleLines()
        self.on_console = None
        self.on_command = None
        self.boot_timeout = 0.01
        self.spec: Any = SimpleNamespace(backend=backend.name)
        self.backend = backend
        self._reboot_error = None
        self._exit_code = None
        self._exited = anyio.Event()
        self._settled = anyio.Event()
        self.then = then
        self.reply = reply

    @property
    def name(self) -> str:
        return "one"

    @property
    def _agent(self) -> Any:
        return SimpleNamespace(reboot=self.asked, poweroff=self.asked)

    async def asked(self) -> None:
        self.then(self)
        if self.reply is not None:
            raise self.reply


def comes_back(vm: Powered) -> None:
    vm._settled.set()


def stops(vm: Powered) -> None:
    vm._exit_code = 0
    vm._exited.set()
    vm._settled.set()


def fails_to_boot(vm: Powered) -> None:
    vm._reboot_error = "no kernel"
    vm._settled.set()


def nothing(vm: Powered) -> None:
    pass


def reboot(then: Callable[[Powered], None], **options: Any) -> None:
    async def main() -> None:
        await Powered(then, **options).reboot(timeout=0.05)

    anyio.run(main)


def test_a_reboot_ends_when_the_guest_is_back() -> None:
    reboot(comes_back)


def test_a_lost_reply_is_no_failure() -> None:
    reboot(comes_back, reply=EOFError())


def test_an_agent_that_refuses_is_a_failure() -> None:
    with pytest.raises(RuntimeError, match="asks systemd"):
        reboot(nothing, reply=RuntimeError("reboot asks systemd"))


@pytest.mark.parametrize(
    ("then", "message"),
    [
        (fails_to_boot, "did not come back from its reboot: no kernel"),
        (stops, "stopped instead of rebooting, exit 0"),
        (nothing, "did not reboot in time"),
    ],
)
def test_a_guest_that_is_not_back_raises(then: Callable[[Powered], None], message: str) -> None:
    with pytest.raises(MachineError, match=message):
        reboot(then)


def test_a_backend_that_stops_at_a_reboot_refuses_before_it_asks() -> None:
    asked: list[Powered] = []
    with pytest.raises(MachineError, match="a uml guest stops when it reboots"):
        reboot(asked.append, backend=Uml)
    assert asked == []


def test_a_power_off_returns_the_exit_code() -> None:
    async def main() -> None:
        assert await Powered(stops).power_off() == 0
        with pytest.raises(MachineError, match="did not power off in time"):
            await Powered(nothing).power_off(timeout=0.01)

    anyio.run(main)
