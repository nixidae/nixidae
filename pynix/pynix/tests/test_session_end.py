"""Who collects garbage when a session closes: a library does, a command does not.

A closed evaluator holds its store connections until a collection
(nixidae/nixidae#696). A program that uses :mod:`pynix.api` goes on, so it has
to collect. A command ends its process, and the collection costs 4 s of CPU
after a NixOS system (nixidae/nixidae#2430).
"""

from __future__ import annotations

import huggorm.session
import pytest

from pynix._impl import main
from pynix._util import process_ends_after
from pynix.api import EvaluationTarget, evaluate_json

#: The suite's shared session never closes, so it would ask for no collection.
pytestmark = pytest.mark.fresh_evaluator


@pytest.fixture
def collections(monkeypatch: pytest.MonkeyPatch) -> list[None]:
    calls: list[None] = []

    async def count() -> None:
        calls.append(None)

    monkeypatch.setattr(huggorm.session, "boehm_gc", lambda: True)
    monkeypatch.setattr(huggorm.session, "collect_garbage", count)
    return calls


async def _evaluate() -> None:
    target = EvaluationTarget(file=None, attr=None, flake=None, expr="1 + 1")
    assert await evaluate_json(target, store="dummy://") == 2


async def test_a_library_call_collects(collections: list[None]) -> None:
    await _evaluate()

    assert len(collections) == 1


def test_a_command_does_not_collect(collections: list[None]) -> None:
    main.run(_evaluate)

    assert collections == []


async def test_a_library_call_after_a_command_collects(collections: list[None]) -> None:
    with process_ends_after():
        await _evaluate()
    await _evaluate()

    assert len(collections) == 1
