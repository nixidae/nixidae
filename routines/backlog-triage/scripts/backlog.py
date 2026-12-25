"""List nixidae's open issues with leads that they are out of date, one JSON line each, the longest untouched first.

Run from the root of the repository: ``python3 backlog.py [--source NAME] [--limit N]``. It needs ``gh``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any

REPOSITORY = "nixidae/nixidae"
ONE_TRACKER = "2026-10-20"
"""From this day a bare ``#N`` in a commit is this tracker's number; before it, the number of a source's old tracker."""
SKIPPED = frozenset({"user-initiated", "off-main", "upstream"})
OUTSIDE = frozenset({"NONE", "CONTRIBUTOR", "FIRST_TIMER", "FIRST_TIME_CONTRIBUTOR"})
FILE = re.compile(r"[\w.-]+(?:/[\w.-]+)*\.(?:py|nix|cc|hh|cpp|hpp|rs|go|md|toml|yml)\b")
REFERENCE = re.compile(r"(?<![\w/])(?:nixidae/nixidae)?#(\d+)\b")

type Issue = dict[str, Any]
"""An issue as GitHub's API gives it."""


def run(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def pages(path: str) -> list[Issue]:
    return [item for page in json.loads(run("gh", "api", "--paginate", "--slurp", path)) for item in page]


def commits_by_issue() -> dict[int, list[str]]:
    """The commits of ``main`` that name each issue, since :data:`ONE_TRACKER`."""
    found: dict[int, list[str]] = defaultdict(list)
    for entry in run("git", "log", f"--since={ONE_TRACKER}", "--format=%h%x1f%B%x1e", "main").split("\x1e"):
        commit, _, message = entry.strip().partition("\x1f")
        for number in {int(number) for number in REFERENCE.findall(message)}:
            found[number].append(commit)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source")
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()
    query = f"repos/{REPOSITORY}/issues?per_page=100&sort=updated&direction=asc"
    if args.source:
        query += f"&labels=source:%20{args.source}"
    with ThreadPoolExecutor() as pool:
        issues, comments, every_open = pool.map(
            pages,
            (
                f"{query}&state=open",
                f"repos/{REPOSITORY}/issues/comments?per_page=100",
                f"repos/{REPOSITORY}/issues?per_page=100&state=open",
            ),
        )
    commented = {
        int(comment["issue_url"].rsplit("/", 1)[1]) for comment in comments if comment["author_association"] in OUTSIDE
    }
    is_open = {issue["number"] for issue in every_open}
    tracked = run("git", "ls-files").splitlines()
    commits = commits_by_issue()
    shown = 0
    for issue in issues:
        labels = [label["name"] for label in issue["labels"]]
        outside = issue["author_association"] in OUTSIDE or issue["number"] in commented
        if "pull_request" in issue or outside or SKIPPED.intersection(labels):
            continue
        if shown == args.limit:
            break
        shown += 1
        body = issue["body"] or ""
        named = sorted({name.removeprefix("./") for name in FILE.findall(body)})
        row = {
            "number": issue["number"],
            "title": issue["title"],
            "updated": issue["updated_at"][:10],
            "labels": labels,
            "comments": issue["comments"],
            "missing_paths": [name for name in named if not any(f"/{path}".endswith(f"/{name}") for path in tracked)],
            "commits": commits[issue["number"]][:5],
            "closed_refs": sorted({int(n) for n in REFERENCE.findall(body)} - is_open - {issue["number"]}),
        }
        print(json.dumps(row))


if __name__ == "__main__":
    main()
