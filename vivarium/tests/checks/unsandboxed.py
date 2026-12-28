"""Is the unsandboxed variant marked, and does its check hold only links?

A builder that runs builds without a sandbox can write anything into its
outputs. So its attempt goes only to a builder that offers `unsandboxed`,
and the check, which the caller's machine builds, copies nothing out of it.

    unsandboxed FACTS_JSON CHECK ATTEMPT
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import NoReturn, TypedDict


class Shape(TypedDict):
    """The part of a derivation that `tests/unsandboxed/default.nix` reads."""

    name: str
    command: str
    noChroot: bool
    features: list[str]
    local: bool
    fixed: bool


class Pair(TypedDict):
    check: Shape
    attempt: Shape


class Facts(TypedDict):
    qemu: Pair
    swapped: Pair
    krun: Pair
    uml: Pair
    limited: Pair
    sandboxed: Pair
    refused: dict[str, bool]


def fail(why: str) -> NoReturn:
    sys.exit(f"FAIL: {why}")


def marked(name: str, pair: Pair, features: set[str]) -> None:
    attempt, check = pair["attempt"], pair["check"]
    if not attempt["noChroot"] or set(attempt["features"]) != features:
        fail(f"{name}: the attempt is not marked: {attempt['noChroot']}, {attempt['features']}")
    if attempt["local"]:
        fail(f"{name}: the attempt prefers the caller's machine")
    if attempt["fixed"]:
        fail(f"{name}: the attempt's output path is not bound to its derivation")
    if check["noChroot"] or check["features"] or not check["local"]:
        fail(f"{name}: the check is not an ordinary local build: {check}")
    print(f"ok: {name} asks for {sorted(features)}, and its check is an ordinary build")


def limit(name: str, pair: Pair, wanted: str | None) -> None:
    words = pair["attempt"]["command"].split()
    found = words[words.index("--timeout") + 1] if "--timeout" in words else None
    if found != wanted:
        fail(f"{name}: --timeout is {found}, not {wanted}")
    print(f"ok: {name} runs with --timeout {wanted}")


def only_links(check: Path, attempt: Path) -> None:
    entries = {path.name: path for path in check.iterdir()}
    if not {"attempt", "log", "report.json", "artifacts"} <= entries.keys():
        fail(f"the check links too little: {sorted(entries)}")
    for path in entries.values():
        if not path.is_symlink():
            fail(f"{path} is not a link")
        if not path.readlink().is_relative_to(attempt):
            fail(f"{path} links {path.readlink()}, outside {attempt}")
    print(f"ok: the check holds {len(entries)} links into its attempt, and nothing else")


def main() -> None:
    # The keys are the Nix file's, so the shape is `Facts`.
    facts: Facts = json.loads(Path(sys.argv[1]).read_text())
    for name, pair in (("qemu", facts["qemu"]), ("swapped", facts["swapped"]), ("krun", facts["krun"])):
        marked(name, pair, {"unsandboxed", "kvm"})
    marked("uml", facts["uml"], {"unsandboxed"})

    sandboxed = facts["sandboxed"]["attempt"]
    if sandboxed["noChroot"] or "unsandboxed" in sandboxed["features"]:
        fail(f"the sandboxed attempt is marked: {sandboxed}")

    limit("unsandboxed", facts["qemu"], "3600")
    limit("a test with its own timeout", facts["limited"], None)
    limit("sandboxed", facts["sandboxed"], None)

    for name, refused in facts["refused"].items():
        if not refused:
            fail(f"{name} evaluates, and it cannot run without a sandbox")
        print(f"ok: {name} is refused")

    only_links(Path(sys.argv[2]), Path(sys.argv[3]))


if __name__ == "__main__":
    main()
