"""``docs/architecture.md`` names only files that exist.

Run from the huggorm directory. A back-quoted path must be the end of the
path of a file or directory in the tree: ``decl/store.py`` stands for the
one in ``huggorm_decl``. The front door is generated, so it is named here.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DOC = Path("docs/architecture.md")
TREES = ("packages", "nix", "docs")
GENERATED = frozenset({"huggorm/__init__.py", "huggorm/aio.py"})
QUOTED = re.compile(r"`([^`\n]+)`")
PATH = re.compile(r"[\w.-]+(?:/[\w.-]+)*(?:/|\.(?:py|md|nix|hpp))")
FEWEST_PATHS = 30


def tree_paths(root: Path) -> set[str]:
    """Each file and directory of the scanned trees, a directory with a final slash."""
    paths: set[str] = set()
    for tree in TREES:
        paths.add(f"/{tree}/")
        for path in (root / tree).rglob("*"):
            name = f"/{path.relative_to(root)}"
            paths.add(f"{name}/" if path.is_dir() else name)
    return paths


def quoted_paths(text: str) -> list[str]:
    """Each back-quoted path in *text*."""
    return [name for name in QUOTED.findall(text) if PATH.fullmatch(name)]


def missing(names: list[str], present: set[str]) -> list[str]:
    """Each of *names* that is the end of no path in *present*."""
    return [name for name in names if name not in GENERATED and not any(path.endswith(f"/{name}") for path in present)]


def main() -> int:
    """Print each dead name, and answer how the process exits."""
    names = quoted_paths(DOC.read_text(encoding="utf-8"))
    if len(names) < FEWEST_PATHS:
        print(f"{DOC}: found {len(names)} paths, so the scanner does not read the page", file=sys.stderr)
        return 1
    dead = missing(names, tree_paths(Path()))
    for name in dead:
        print(f"{DOC}: `{name}` does not exist", file=sys.stderr)
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main())
