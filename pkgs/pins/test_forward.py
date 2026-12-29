"""A moving pin never goes back: a channel can stand behind what main holds."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from pins import backwards

if TYPE_CHECKING:
    from pins import Lock


class History:
    """A repository whose commits are named by their place in it."""

    def holds(self, repo: str, sha: str, older: str) -> bool:
        assert repo in ("NixOS/nixpkgs", "NixOS/nix")
        return int(older) <= int(sha)


def lock(nixpkgs: int, nix: int) -> Lock:
    places = {"nixpkgs": ("nixpkgs", nixpkgs), "nix-master": ("nix", nix)}
    return {"nodes": {n: {"locked": {"owner": "NixOS", "repo": r, "rev": str(at)}} for n, (r, at) in places.items()}}


@pytest.mark.parametrize(
    ("moved", "expected"),
    [
        pytest.param((5, 5), [], id="same"),
        pytest.param((6, 6), [], id="forward"),
        pytest.param((4, 5), ["nixpkgs"], id="one-back"),
        pytest.param((4, 6), ["nixpkgs"], id="one-back-one-forward"),
        pytest.param((4, 4), ["nixpkgs", "nix-master"], id="both-back"),
    ],
)
def test_the_pins_that_go_back_are_named(moved: tuple[int, int], expected: list[str]) -> None:
    assert backwards(History(), lock(5, 5), lock(*moved)) == expected
