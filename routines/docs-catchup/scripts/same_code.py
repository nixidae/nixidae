"""Fail when a Python file changed more than its docstrings and comments since this work left REV.

Run from the root of the repository: ``python3 same_code.py REV``. Other files are listed, not judged.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def code(text: str) -> str:
    """The syntax tree of *text* without docstrings; ``ast`` holds no comments."""
    tree = ast.parse(text)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list):
            body[:] = [
                item
                for item in body
                if not (
                    isinstance(item, ast.Expr)
                    and isinstance(item.value, ast.Constant)
                    and isinstance(item.value.value, str)
                )
            ]
    return ast.dump(tree)


def main() -> None:
    # Not REV itself: what others landed there since is no change of this work.
    base = git("merge-base", sys.argv[1], "HEAD").strip()
    changed = False
    for line in git("diff", "--name-status", "--no-renames", base).splitlines():
        status, name = line.split("\t")
        if name.endswith((".md", ".dot", "flake.lock")):
            continue
        if status != "M" or not name.endswith(".py"):
            print(f"look at it: {status} {name}")
        elif code(git("show", f"{base}:{name}")) != code(Path(name).read_text()):
            changed = True
            print(f"CODE CHANGED: {name}")
    sys.exit(changed)


if __name__ == "__main__":
    main()
