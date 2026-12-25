"""Which release a CI action moves to (nixidae/security#43). No guest runs GitHub, so a table stands in for it."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest

from actions import MIN_AGE, Commit, Forge, Move, Pin, Release, message, move, moves, pins, read_message, rewrite

NOW = datetime(2026, 12, 25, tzinfo=UTC)
OLD = NOW - timedelta(days=100)
FRESH = NOW - MIN_AGE + timedelta(minutes=1)
PINNED = "a" * 40
NEWER = "b" * 40


def sha(tag: str) -> str:
    return tag.encode().hex().ljust(40, "0")


@dataclass
class Table(Forge):
    """Releases by tag. `behind` holds what the pinned commit already contains."""

    listed: list[Release]
    dates: dict[str, datetime] = field(default_factory=dict)
    behind: set[str] = field(default_factory=set)

    def releases(self, repo: str) -> list[Release]:
        assert repo == "o/act"
        return self.listed

    def tagged(self, repo: str, tag: str) -> Commit:
        return Commit(sha(tag), self.dates.get(tag, OLD))

    def holds(self, repo: str, sha: str, older: str) -> bool:
        return older in self.behind


def target(forge: Forge, ref: str = "main", *, tested: bool = True) -> str | None:
    made = move(Pin("o/act", PINNED, ref), forge, NOW, tested=tested)
    return made.tag if made else None


def test_the_newest_version_is_taken_not_the_last_published() -> None:
    assert target(Table([Release("v3.9.0", OLD + timedelta(days=9)), Release("v10.0.0", OLD), Release("v9.1.0", OLD)])) == "v10.0.0"


@pytest.mark.parametrize(
    "young",
    [
        Release("v2.0.0", FRESH),
        Release("v2.0.0", None),
        Release("v2.0.0", OLD, prerelease=True),
        Release("v2.0.0", OLD, draft=True),
        Release("v2", OLD),
        Release("nightly", OLD),
    ],
    ids=["fresh", "undated", "prerelease", "draft", "moving-tag", "no-version"],
)
def test_what_is_no_old_published_release_is_passed_over(young: Release) -> None:
    assert target(Table([young, Release("v1.0.0", OLD)])) == "v1.0.0"
    assert target(Table([young])) is None


def test_a_release_is_old_enough_at_fourteen_days() -> None:
    assert target(Table([Release("v2.0.0", NOW - MIN_AGE)])) == "v2.0.0"


def test_a_tag_moved_to_a_new_commit_is_passed_over() -> None:
    forge = Table([Release("v2.0.0", OLD), Release("v1.0.0", OLD)], dates={"v2.0.0": FRESH})
    assert target(forge) == "v1.0.0"


def test_a_pin_never_goes_back() -> None:
    forge = Table([Release("v2.0.0", OLD)])
    assert target(forge, "v2.1.0") is None
    forge.behind = {sha("v2.0.0")}
    assert target(forge, "main") is None


def test_an_action_no_daily_workflow_runs_stays_in_its_major_version() -> None:
    forge = Table([Release("v2.0.0", OLD), Release("v1.4.0", OLD)])
    assert target(forge, "v1", tested=False) == "v1.4.0"
    assert target(forge, "v1", tested=True) == "v2.0.0"


TEXT = f"""\
  uses = "o/act@{PINNED}"; # main
  steps = [ {{ uses = "o/act@{PINNED}"; }} ]; # v1
  - uses: o/act/sub@{PINNED} # v1
    uses: "o/act@{PINNED}"
  uses = "o/other@{PINNED}"; # main
  # o/act@{PINNED} in prose
"""


def test_each_spelling_is_read_and_rewritten() -> None:
    assert {(p.action, p.ref) for p in pins(TEXT)} == {
        ("o/act", "main"),
        ("o/act", "v1"),
        ("o/act/sub", "v1"),
        ("o/act", ""),
        ("o/other", "main"),
    }
    assert rewrite(TEXT, [Move("o/act", PINNED, NEWER, "v2.0.0")]) == f"""\
  uses = "o/act@{NEWER}"; # v2.0.0
  steps = [ {{ uses = "o/act@{NEWER}"; }} ]; # v2.0.0
  - uses: o/act/sub@{PINNED} # v1
    uses: "o/act@{NEWER}" # v2.0.0
  uses = "o/other@{PINNED}"; # main
  # o/act@{PINNED} in prose
"""


def test_one_commit_of_an_action_moves_once() -> None:
    found = {Pin("o/act", PINNED, "main"), Pin("o/act", PINNED, "v1")}
    forge = Table([Release("v2.0.0", OLD), Release("v1.4.0", OLD)])
    assert [m.tag for m in moves(found, set(), forge, NOW)] == ["v1.4.0"]
    assert [m.tag for m in moves(found, {("o/act", PINNED)}, forge, NOW)] == ["v2.0.0"]


def test_land_reads_the_moves_that_bump_wrote() -> None:
    made = [Move("o/act", PINNED, NEWER, "v2.0.0"), Move("o/act/sub", PINNED, NEWER, "v2.0.0")]
    assert read_message(message(made)) == made
