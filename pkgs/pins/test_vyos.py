"""Which VyOS release the pin moves to (nixidae/nixidae#2331)."""

from __future__ import annotations

from datetime import date
from typing import Any

from vyos import due, newest


def release(version: str, *, iso: bool = True, digest: str | None = "sha256:00", **fields: Any) -> dict[str, Any]:
    name = f"vyos-{version}-generic-amd64.iso"
    assets: list[dict[str, str | None]] = [{"name": f"{name}.minisig", "digest": "sha256:11", "browser_download_url": "https://e/sig"}]
    if iso:
        assets.append({"name": name, "digest": digest, "browser_download_url": f"https://e/{name}"})
    return {"tag_name": version, "draft": False, "prerelease": False, "assets": assets, **fields}


def test_the_newest_release_with_an_iso_wins() -> None:
    assert newest([release("2"), release("1")]) == {
        "version": "2",
        "url": "https://e/vyos-2-generic-amd64.iso",
        "hash": "sha256:00",
    }


def test_the_pin_moves_at_fourteen_days() -> None:
    pin = {"version": "2026.12.24-0014-rolling"}
    assert not due(pin, date(2027, 1, 6))
    assert due(pin, date(2027, 1, 7))


def test_a_release_that_cannot_be_fetched_is_passed_over() -> None:
    unusable = [
        release("5", iso=False),
        release("4", digest=None),
        release("3", draft=True),
        release("2", prerelease=True),
    ]
    found = newest([*unusable, release("1")])
    assert found is not None
    assert found["version"] == "1"
    assert newest(unusable) is None
