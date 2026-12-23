"""Do the graphs and the architecture pages of each source name code that exists?

A node of a Graphviz graph under ``docs/`` names its code with two attributes: ``file``, a path from the source's
root, and ``symbol``, a definition in that file (``name`` or ``Class.method``). For each graph:

- the file exists, and defines each part of the symbol;
- in a graph that names code, each node has a label or a file. An edge to a misspelt node makes a new node with
  neither.

A page under ``docs/architecture/`` names a file as a path in back quotes. A file of the source ends with that path.

It does not check that an edge or a sentence is true.

    doc-graphs.py DOT NAME=DIRECTORY...
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

DEFINES: Final[dict[str, str]] = {
    ".py": r"^\s*(?:async\s+)?def {name}\b|^\s*class {name}\b|^\s*{name}\s*[:=]",
    ".nix": r"(?:^|[\s.]){name}\s*=|\binherit\b[^;]*\b{name}\b",
    ".rs": r"\b(?:fn|struct|enum|const|static) {name}\b",
}
FENCE: Final = re.compile(r"^(`{3,})[^\n]*\n.*?^\1", re.DOTALL | re.MULTILINE)
QUOTED: Final = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
SOURCE_PATH: Final = re.compile(r"^[\w.-]+(?:/[\w.-]+)+\.(?:py|nix|rs|dot|toml|cc|cpp|hh)$")
# What Graphviz answers for a node whose graph gives it no label.
NO_LABEL: Final = "\\N"


@dataclass(frozen=True, slots=True)
class Node:
    name: str
    label: str
    file: str | None
    symbol: str | None


def nodes(dot: str, graph: Path) -> list[Node]:
    answer = subprocess.run([dot, "-Tdot_json", str(graph)], check=True, capture_output=True, text=True)
    document = json.loads(answer.stdout)
    # The subgraphs come first in `objects`, and `_subgraph_cnt` counts them.
    return [
        Node(entry["name"], entry.get("label", NO_LABEL), entry.get("file"), entry.get("symbol"))
        for entry in document.get("objects", [])[document["_subgraph_cnt"] :]
    ]


def undefined(path: Path, symbol: str) -> list[str]:
    """The parts of *symbol* that *path* defines nowhere."""
    pattern = DEFINES.get(path.suffix)
    if pattern is None:
        return [f"{symbol} (no rule for {path.suffix} files)"]
    text = path.read_text()
    return [
        part
        for part in symbol.split(".")
        if re.search(pattern.format(name=re.escape(part)), text, re.MULTILINE) is None
    ]


def graph_problems(root: Path, found: list[Node]) -> list[str]:
    if not any(node.file for node in found):
        return []
    problems: list[str] = []
    for node in found:
        if node.file is None:
            if node.label == NO_LABEL:
                problems.append(f"the node {node.name} has no label and no file: does an edge misspell a node?")
            continue
        if not (root / node.file).is_file():
            problems.append(f"{node.name}: {node.file} does not exist")
        elif node.symbol is not None and (missing := undefined(root / node.file, node.symbol)):
            problems.append(f"{node.name}: {node.file} defines no {', '.join(missing)} (of {node.symbol})")
    return problems


def page_problems(files: set[str], page: str) -> list[str]:
    return [
        f"`{name}` is no file of this source"
        for name in QUOTED.findall(FENCE.sub("", page))
        if SOURCE_PATH.match(name) and not any(f"/{file}".endswith(f"/{name}") for file in files)
    ]


def main() -> None:
    dot, sources = sys.argv[1], dict(argument.split("=", 1) for argument in sys.argv[2:])
    problems: list[str] = []
    graphs = named = pages = 0
    for source, directory in sources.items():
        root = Path(directory)
        for graph in sorted((root / "docs").rglob("*.dot")):
            graphs += 1
            found = nodes(dot, graph)
            named += sum(node.file is not None for node in found)
            problems += [f"{source}/{graph.relative_to(root)}: {why}" for why in graph_problems(root, found)]
        architecture = sorted((root / "docs" / "architecture").rglob("*.md"))
        files = {str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()} if architecture else set()
        for page in architecture:
            pages += 1
            problems += [f"{source}/{page.relative_to(root)}: {why}" for why in page_problems(files, page.read_text())]
    if named == 0 or pages == 0:
        sys.exit(f"read {named} nodes that name code and {pages} pages: the check reads nothing")
    if problems:
        sys.exit("\n".join(problems))
    print(f"ok: {graphs} graphs, {named} nodes that name code, {pages} pages")


if __name__ == "__main__":
    main()
