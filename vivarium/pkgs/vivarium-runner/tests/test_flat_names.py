"""The flat names forward to the groups, and the warning names the line that calls."""

from __future__ import annotations

import anyio
import pytest
from vivarium_runner import Machine


class Asked(Machine):
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def ask[T](self, what: str, call: object, timeout: float) -> T:
        self.asked.append(what)
        return "active"  # type: ignore[return-value]  # the one call's answer


def test_a_flat_name_warns_with_the_new_one() -> None:
    vm = Asked()

    async def main() -> str:
        return await vm.unit_state("web")

    with pytest.warns(DeprecationWarning, match=r"use units\.state") as raised:
        assert anyio.run(main) == "active"
    assert vm.asked == ["unit_state web"]
    assert raised[0].filename == __file__
