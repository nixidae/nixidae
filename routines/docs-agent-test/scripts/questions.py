"""Print the questions of one project, without the answers.

    python3 routines/docs-agent-test/scripts/questions.py PROJECT

The agent under test gets this text and nothing of the task file.
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

TASKS = Path(__file__).resolve().parents[1] / "tasks"


def main() -> None:
    project = sys.argv[1]
    for task in tomllib.loads((TASKS / f"{project}.toml").read_text())["task"]:
        print(f"## {task['id']}\n\n{task['question'].strip()}\n")


if __name__ == "__main__":
    main()
