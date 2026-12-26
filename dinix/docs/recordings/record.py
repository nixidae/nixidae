"""The scenario of dinix's docs.

From ``docs/recordings/``: ``nix-shell --run 'python3 record.py'``.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "nix" / "shared"))

from pymux_recording import Terminal, main


def services(terminal: Terminal) -> None:
    example = "--file ./dev.nix examples.features.dependencies"
    terminal.run("cd ../..")
    terminal.prepare(f"nix build {example} --no-link 2> /dev/null")
    terminal.record()
    terminal.type(f"nix run {example}\n")
    terminal.wait("worker .*started", timeout=900)
    terminal.hold(3)
    terminal.key("Down")
    terminal.key("l")
    terminal.wait("accepting connections")
    terminal.hold(3)
    terminal.key("x")
    terminal.wait("database: stopped")
    terminal.hold(4)
    terminal.key("Down")
    terminal.key("s")
    terminal.wait("migrate: started")
    terminal.hold(5)


if __name__ == "__main__":
    main(HERE, {"services": (services, 110, 22)})
