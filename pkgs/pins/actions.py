"""
Which release each CI action moves to, and the files that name it.

An action runs with the repository's secrets, and the daily branch runs a new
one before any test gives a verdict. So age stands between a release and those
secrets: only a published release at least `MIN_AGE` old is taken, because a
stolen one is found in days (nixidae/security#43).

A tag can move after its release is published. The commit it names now must be
that old too. Git lets a committer write any date, so this stops a careless
thief only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable

MIN_AGE: Final = timedelta(days=14)

# `uses = "owner/name@sha"; # ref` in Nix, `uses: owner/name@sha # ref` in YAML.
USES: Final = re.compile(
    r"""(?P<head>\buses\s*[:=]\s*"?)(?P<action>[\w.-]+/[\w./-]+)@(?P<sha>[0-9a-f]{40})(?P<tail>[^#\n]*)(?:\#[ \t]*(?P<ref>[^\n]*))?$""",
    re.MULTILINE,
)
# A release's own tag. `v7` and `v7.0` follow later releases.
FULL: Final = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
SOME: Final = re.compile(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?")
# One line of the commit message, which `land` reads back.
MOVED: Final = re.compile(r"^- (\S+)@([0-9a-f]{40}) to ([0-9a-f]{40}) \((\S+)\)$", re.MULTILINE)


@dataclass(frozen=True, slots=True, order=True)
class Pin:
    """An action at a commit, and what the comment beside it says."""

    action: str
    sha: str
    ref: str = ""

    @property
    def repo(self) -> str:
        return "/".join(self.action.split("/")[:2])


@dataclass(frozen=True, slots=True)
class Release:
    tag: str
    published: datetime | None
    prerelease: bool = False
    draft: bool = False


@dataclass(frozen=True, slots=True)
class Commit:
    sha: str
    date: datetime


@dataclass(frozen=True, slots=True, order=True)
class Move:
    action: str
    old: str
    new: str
    tag: str


class Forge(Protocol):
    """What GitHub says about an action's repository."""

    def releases(self, repo: str) -> list[Release]: ...

    def tagged(self, repo: str, tag: str) -> Commit: ...

    def holds(self, repo: str, sha: str, older: str) -> bool:
        """Is *older* in the history of *sha*, or *sha* itself?"""
        ...


def pins(text: str) -> set[Pin]:
    return {Pin(m["action"], m["sha"], (m["ref"] or "").strip()) for m in USES.finditer(text)}


def version(tag: str) -> tuple[int, ...] | None:
    """`v4` is `(4,)`; a branch is None."""
    found = SOME.fullmatch(tag)
    return tuple(int(part) for part in found.groups() if part is not None) if found else None


def old_enough(when: datetime | None, now: datetime) -> bool:
    return when is not None and now - when >= MIN_AGE


def candidates(releases: Iterable[Release], now: datetime, major: int | None) -> list[Release]:
    """The releases an action may move to, newest version first."""
    fit = [
        (number, r)
        for r in releases
        if FULL.fullmatch(r.tag)
        and not (r.draft or r.prerelease)
        and old_enough(r.published, now)
        and (number := version(r.tag)) is not None
        and major in (None, number[0])
    ]
    return [r for _, r in sorted(fit, key=lambda pair: pair[0], reverse=True)]


def move(pin: Pin, forge: Forge, now: datetime, *, tested: bool) -> Move | None:
    """Where *pin* goes. An action that no daily workflow runs stays in the major version its comment names."""
    current = version(pin.ref)
    major = current[0] if current and not tested else None
    for release in candidates(forge.releases(pin.repo), now, major):
        if current is not None and len(current) == 3 and version(release.tag) <= current:
            return None
        commit = forge.tagged(pin.repo, release.tag)
        if not old_enough(commit.date, now):
            continue
        # The pin is this release, or a later commit of a branch.
        if forge.holds(pin.repo, pin.sha, commit.sha):
            return None
        return Move(pin.action, pin.sha, commit.sha, release.tag)
    return None


def moves(found: Iterable[Pin], tested: set[tuple[str, str]], forge: Forge, now: datetime) -> list[Move]:
    """One move for each action and commit, whatever the comments beside it say."""
    by_commit: dict[tuple[str, str], Pin] = {}
    for pin in sorted(found):
        kept = by_commit.setdefault((pin.action, pin.sha), pin)
        if version(kept.ref) is None and version(pin.ref) is not None:
            by_commit[pin.action, pin.sha] = pin
    return sorted(
        made for key, pin in by_commit.items() if (made := move(pin, forge, now, tested=key in tested)) is not None
    )


def rewrite(text: str, made: Iterable[Move]) -> str:
    """*text* with each move done, and the release's tag as the comment."""
    to = {(m.action, m.old): m for m in made}

    def one(match: re.Match[str]) -> str:
        there = to.get((match["action"], match["sha"]))
        if there is None:
            return match[0]
        return f"{match['head']}{there.action}@{there.new}{match['tail'].rstrip()} # {there.tag}"

    return USES.sub(one, text)


def message(made: Iterable[Move]) -> str:
    lines = "\n".join(f"- {m.action}@{m.old} to {m.new} ({m.tag})" for m in made)
    return f"Move the CI actions to their releases\n\n{lines}\n\nWritten by pins."


def read_message(text: str) -> list[Move]:
    return [Move(*found) for found in MOVED.findall(text)]
