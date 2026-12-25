"""List the commits since COMMIT that can matter to the documentation, one JSON line each, oldest first.

Run from the root of the repository: ``python3 landed.py COMMIT [--source NAME]``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import PurePosixPath

LOCKS = "Written by lock-subtrees."
QUIET = re.compile(r"(^|/)(tests?|docs)/|(^|/)flake\.lock$|\.md$")
NAMES = {
    "option": re.compile(r"^\s*([\w.\"-]+)\s*=\s*(?:lib\.)?(?:mkOption|mkEnableOption)\b"),
    "flag": re.compile(r"[\"'](--[a-z][\w-]+)[\"']"),
    "field": re.compile(r"^    ([a-z]\w+): .*(?:=|Field\()"),
}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def names(patch: str) -> dict[str, list[str]]:
    """What the diff adds and removes, as ``+name`` and ``-name``; a name on both sides only moved."""
    found: dict[str, list[str]] = {}
    for kind, pattern in NAMES.items():
        sides: dict[str, set[str]] = {"+": set(), "-": set()}
        for line in patch.splitlines():
            if line[:1] in sides and not line.startswith(("+++", "---")):
                sides[line[0]].update(pattern.findall(line[1:]))
        changed = [f"{sign}{name}" for sign, other in ("+-", "-+") for name in sorted(sides[sign] - sides[other])]
        if changed:
            found[kind] = changed
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("--source")
    args = parser.parse_args()
    for commit in git("rev-list", "--reverse", "--no-merges", f"{args.commit}..HEAD").split():
        message = git("show", "--no-patch", "--format=%s%n%b", commit)
        if LOCKS in message:
            continue
        files = git("show", "--name-only", "--format=", commit).split()
        loud = [name for name in files if not QUIET.search(name)]
        sources = sorted({PurePosixPath(name).parts[0] for name in loud})
        if not loud or (args.source and args.source not in sources):
            continue
        row = {
            "commit": commit[:10],
            "subject": message.split("\n", 1)[0],
            "sources": sources,
            "docs_too": any("docs/" in name or name.endswith(".md") for name in files),
            "names": names(git("show", "--format=", commit, "--", *loud)),
        }
        print(json.dumps(row))


if __name__ == "__main__":
    main()
