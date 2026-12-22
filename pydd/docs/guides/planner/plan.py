"""One node for each line of a file, and a root that joins them."""

from __future__ import annotations

from pathlib import Path

from pydd import Derivation, Node, Planner

planner = Planner.from_environ()
sh = planner.menu["sh"]


def node(name: str, script: str, reads: list[Node]) -> Derivation:
    return Derivation(
        name=name,
        system=planner.system,
        builder=f"{sh}/bin/sh",
        args=["-c", script],
        srcs=[sh],
        drvs={path: outputs for drv in reads for path, outputs in drv.needs().items()},
    )


lines = Path(planner.menu["text"]).read_text().split()
nodes = [planner.add(node(f"line-{line}", f'echo "node {line}" > $out', [])) for line in lines]

script = "; ".join(f"read -r line < {drv.output()}; echo $line" for drv in nodes)
planner.submit(planner.add(node("lines", f"{{ {script}; }} > $out", nodes)))
