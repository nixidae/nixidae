"""Which run on main says if a workflow passes there, and so holds the pins or not."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pins
import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

REPLACED = "Canceling since a higher priority waiting request for nixkube: tests-refs/heads/main exists"
BY_HAND = "The run was canceled by @someone."
TIMED_OUT = "The job has exceeded the maximum execution time of 1h30m0s"
FAILED = pins.Run("w.yml", "completed", "failure", "https://e/tested")


def found(number: int, conclusion: str, title: str = "w") -> dict[str, Any]:
    return {
        "id": number,
        "status": "completed",
        "conclusion": conclusion,
        "html_url": f"https://e/{number}",
        "display_title": title,
    }


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Answers for `gh`: the runs of a workflow, and for each run its jobs as (conclusion, annotation)."""

    def answer(runs: list[dict[str, Any]], jobs: dict[int, list[tuple[str, str | None]]]) -> None:
        def run(*args: str) -> str:
            path = next(a for a in args if a.startswith("repos/")).split("?")[0].split("/")
            if path[-1] == "runs":
                return json.dumps({"workflow_runs": runs})
            if path[-1] == "jobs":
                # One job per page: a run of vivarium has more jobs than a page holds.
                run_id = int(path[-2])
                return json.dumps(
                    [{"jobs": [{"id": run_id * 100 + i, "conclusion": c}]} for i, (c, _) in enumerate(jobs[run_id])]
                )
            job = int(path[-2])
            note = jobs[job // 100][job % 100][1]
            return json.dumps([{"message": m} for m in (note, "The operation was canceled.") if m])

        monkeypatch.setattr(pins, "run", run)

    return answer


@pytest.mark.parametrize("reason", [REPLACED, BY_HAND])
def test_a_cancelled_run_is_passed_over(github: Callable[..., None], reason: str) -> None:
    github([found(2, "cancelled"), found(1, "success")], {2: [("success", None), ("cancelled", reason)]})
    base = pins.baseline("w.yml")
    assert base.url == "https://e/1"
    assert pins.regressed(FAILED, base)


@pytest.mark.parametrize(
    "jobs",
    [
        [("success", None), ("cancelled", TIMED_OUT)],
        [("cancelled", REPLACED), ("failure", None)],
        [("cancelled", REPLACED), ("timed_out", None)],
    ],
)
def test_a_cancelled_run_that_failed_first_is_red(
    github: Callable[..., None], jobs: list[tuple[str, str | None]]
) -> None:
    github([found(2, "cancelled"), found(1, "success")], {2: jobs})
    base = pins.baseline("w.yml")
    assert base.url == "https://e/2"
    assert not pins.regressed(FAILED, base)


def test_a_workflow_with_only_cancelled_runs_counts_as_green(github: Callable[..., None]) -> None:
    github([found(2, "cancelled"), found(1, "cancelled")], {2: [("cancelled", REPLACED)], 1: []})
    assert pins.regressed(FAILED, pins.baseline("w.yml"))


def test_a_narrowed_run_is_no_baseline(github: Callable[..., None]) -> None:
    github([found(2, "failure", "vivarium: CI [select: lan]"), found(1, "success")], {})
    assert pins.baseline("w.yml").url == "https://e/1"


def test_a_cancelled_run_on_the_branch_holds_the_pins(github: Callable[..., None]) -> None:
    github([found(2, "cancelled"), found(1, "success")], {})
    tested = pins.latest_run("w.yml", "abc")
    assert tested.conclusion == "cancelled"
    assert pins.regressed(tested, pins.Run("w.yml", "completed", "success", None))
