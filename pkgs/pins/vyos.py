"""Which VyOS nightly release the vivarium tests boot (nixidae/nixidae#2331).

VyOS keeps its newest 30 releases, about 40 days, so a pin that nothing moves
stops building (nixidae/nixidae#2218).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any, Final

FILE: Final = "vivarium/vyos-release.json"
REPO: Final = "vyos/vyos-nightly-build"

# One release of GitHub's API; its shape is GitHub's.
type Release = Mapping[str, Any]


def newest(releases: Iterable[Release]) -> dict[str, str] | None:
    """The pin of the first release in *releases*, newest first, that carries the ISO and its digest."""
    for release in releases:
        if release["draft"] or release["prerelease"]:
            continue
        version = release["tag_name"]
        for asset in release["assets"]:
            if asset["name"] == f"vyos-{version}-generic-amd64.iso" and asset["digest"]:
                return {"version": version, "url": asset["browser_download_url"], "hash": asset["digest"]}
    return None


def render(pin: Mapping[str, str]) -> str:
    return json.dumps(pin, indent=2, sort_keys=True) + "\n"


def message(before: Mapping[str, str], after: Mapping[str, str]) -> str:
    return f"Move the VyOS pin\n\n{before['version']} to {after['version']}\n\nWritten by pins."
