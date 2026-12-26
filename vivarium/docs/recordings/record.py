"""The scenario of vivarium's docs.

From ``docs/recordings/``: ``nix-shell --run 'python3 record.py'``. It needs ``/dev/kvm``.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "nix" / "shared"))

from pymux_recording import Terminal, main  # noqa: E402 -- sys.path must be extended first


def debug(terminal: Terminal) -> None:
    run = "vivarium run web.qemu --break-on-failure --until-pause --out ./out"
    terminal.run("cp -r web ~/web && chmod -R u+w ~/web && cd ~/web")
    terminal.prepare(f"{run} > /dev/null 2>&1; vivarium ctl --out ./out stop > /dev/null 2>&1; rm -rf ./out")
    terminal.record()
    terminal.type("cat check.py\n")
    terminal.hold(3)
    terminal.type(f"{run}\n", wpm=150)
    terminal.wait("out paused", timeout=300)
    terminal.hold(4)
    terminal.type("vivarium ctl --out ./out exec 'print((await server.succeed(\"ss -tln\")).stdout)'\n", wpm=150)
    terminal.wait(":8080")
    terminal.hold(4)
    terminal.type("sed -i s/:80/:8080/ check.py\n")
    terminal.hold(1)
    terminal.type("vivarium ctl --out ./out inject ./check.py && echo passed\n", wpm=150)
    terminal.wait("^passed")
    terminal.hold(2)
    terminal.type("vivarium ctl --out ./out stop\n", wpm=150)
    terminal.wait("^stopped")
    terminal.hold(3)


if __name__ == "__main__":
    main(HERE, {"debug": (debug, 110, 30)})
