"""`vm.proc`'s readings of `/proc/stat` and `/proc/pressure`."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import anyio
from vivarium_runner import Pressure, Proc, Stall

if TYPE_CHECKING:
    from vivarium_runner import Machine

PROC = {
    "/proc/stat": "cpu  10 0 5 90 0 0 0 0 0 0\ncpu0 5 0 2 45\ncpu1 5 0 3 45\nintr 7 0\nctxt 12\n",
    "/proc/pressure/cpu": "some avg10=52.10 avg60=9.00 avg300=1.25 total=183004\n"
    "full avg10=0.00 avg60=0.00 avg300=0.00 total=0\n",
}


class FakeFiles:
    async def read_text(self, path: str) -> str:
        return PROC[path]


def proc() -> Proc:
    return Proc(cast("Machine", SimpleNamespace(name="a", files=FakeFiles())))


def test_the_sum_of_all_processors_is_not_one_of_them() -> None:
    assert anyio.run(proc().cpus) == 2


def test_pressure_keeps_some_and_full_apart() -> None:
    assert anyio.run(proc().pressure, "cpu") == Pressure(
        some=Stall(avg10=52.10, avg60=9.0, avg300=1.25, total=183004),
        full=Stall(avg10=0.0, avg60=0.0, avg300=0.0, total=0),
    )
