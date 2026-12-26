"""`vm.memory`'s readings of `/proc`, and what a guest that is not running answers."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import anyio
import pytest
from vivarium_runner import MachineError, Memory, Screen
from vivarium_runner.capability import Controls

if TYPE_CHECKING:
    from vivarium_runner import Machine

PROC = {
    "/proc/meminfo": "MemTotal:        1004836 kB\nMemFree:          771520 kB\nHugePages_Total:       0\n",
    "/proc/vmstat": "nr_free_pages 192880\noom_kill 2\npswpout 512\n",
}


class FakeFiles:
    async def read_text(self, path: str) -> str:
        return PROC[path]


def guest() -> Machine:
    fake = SimpleNamespace(name="a", files=FakeFiles(), controls=Controls(), spec=SimpleNamespace(backend="krun"))
    return cast("Machine", fake)


def test_info_is_in_kibibytes_by_name() -> None:
    assert anyio.run(Memory(guest()).info) == {"MemTotal": 1004836, "MemFree": 771520, "HugePages_Total": 0}


def test_counters_are_the_kernels() -> None:
    assert anyio.run(Memory(guest()).counters) == {"nr_free_pages": 192880, "oom_kill": 2, "pswpout": 512}


def test_a_guest_with_no_balloon_refuses_to_shrink() -> None:
    memory = Memory(guest())
    assert not memory.can_resize
    with pytest.raises(MachineError, match="no control channel for its memory"):
        anyio.run(memory.shrink, "256M")


def test_a_guest_with_no_screen_names_the_option() -> None:
    with pytest.raises(MachineError, match=r"vivarium\.display\.enable"):
        _ = Screen(guest()).size
