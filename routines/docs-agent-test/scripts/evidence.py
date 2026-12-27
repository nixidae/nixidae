"""Check that the code still says what the answers of the tasks rest on.

    python3 routines/docs-agent-test/scripts/evidence.py [PROJECT ...]

A piece of evidence is ``path:line: text``, or ``command: ...`` for what a command
printed. This looks for the text in the file, near the line first. It prints one JSON
line for each piece that is not there: check that answer again before you use its
task. ``command`` pieces are listed too, because only a person or an agent can run
them. Exit 1 when a text is not in its file.
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

TASKS = Path(__file__).resolve().parents[1] / "tasks"
PIECE = re.compile(r"(?P<path>[^\s:]+):(?P<line>\d+)(?:-\d+)?: ?(?P<text>.*)", re.DOTALL)


def flat(text: str) -> str:
    return re.sub(r"\s+", "", text)


def problem(piece: str) -> str | None:
    if piece.startswith("command"):
        return "run it again"
    match = PIECE.match(piece)
    if match is None:
        return "not `path:line: text`"
    path = Path(match["path"])
    if not path.is_file():
        return "no such file"
    wanted = flat(match["text"].removesuffix("..."))
    if wanted not in flat(path.read_text()):
        return "the text is not in the file"
    return None


def main() -> None:
    wanted = set(sys.argv[1:])
    dead = 0
    for file in sorted(TASKS.glob("*.toml")):
        if wanted and file.stem not in wanted:
            continue
        for task in tomllib.loads(file.read_text())["task"]:
            for piece in task["evidence"]:
                why = problem(piece)
                if why is not None:
                    dead += why != "run it again"
                    print(json.dumps({"task": task["id"], "why": why, "evidence": piece}))
    sys.exit(1 if dead else 0)


if __name__ == "__main__":
    main()
