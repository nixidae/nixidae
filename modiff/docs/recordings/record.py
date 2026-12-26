"""The scenario of modiff's docs.

From ``docs/recordings/``: ``nix-shell --run 'python3 record.py'``.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "nix" / "shared"))

from pymux_recording import Terminal, main  # noqa: E402 -- sys.path must be extended first


def edit(terminal: Terminal) -> None:
    # The evaluation of the configuration takes some seconds, so it runs before the recording starts.
    terminal.run("modiff")
    terminal.wait(r"base \d", timeout=600)
    terminal.record()
    terminal.hold(2)
    terminal.type("a")
    terminal.type("services.openssh.enable")
    terminal.hold(2)
    terminal.key("Tab")
    terminal.type("true")
    terminal.hold(1)
    terminal.key("Enter")
    terminal.wait(r"edits \d", timeout=600)
    terminal.hold(4)
    # To networking.firewall.allowedTCPPorts.
    for _ in range(6):
        terminal.key("Down")
        terminal.settle()
    terminal.hold(6)


if __name__ == "__main__":
    main(HERE, {"edit": (edit, 120, 32)})
