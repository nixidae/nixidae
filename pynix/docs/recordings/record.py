"""Plays the scenarios of the docs in pymux, and writes each one as an asciicast.

../recordings.md says how to run it.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable

HERE: Final = Path(__file__).resolve().parent
COLUMNS: Final = "100"
PANE: Final = "demo:"


class Terminal:
    """One shell in a pymux server of its own, which no other session shares."""

    def __init__(self, directory: Path, name: str, rows: int) -> None:
        self._socket = directory / "pymux.sock"
        self._name = name
        self._size = ("-x", COLUMNS, "-y", str(rows))
        self._recordings = directory / "pymux" / "recordings"

    def pymux(self, *args: str) -> str:
        command = ["pymux", "-S", str(self._socket), "-f", "/dev/null", *args]
        return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout

    def open(self) -> None:
        state = f"XDG_STATE_HOME={self._socket.parent}"
        shell = "PS1='$ ' exec bash --norc --noprofile"
        server = ["env", state, "pymux", "-S", str(self._socket), "-f", "/dev/null"]
        subprocess.run([*server, "new-session", "-d", "-s", "demo", "-c", str(HERE), *self._size, shell], check=True)

    def close(self) -> None:
        self.pymux("kill-server")

    def prepare(self, command: str) -> None:
        """Run a command to its end before the recording starts."""
        self.run(f"{command}; echo ready-$((1 + 1))")
        self.wait("ready-2", timeout=900)
        self.run("clear")
        self.settle()

    def run(self, command: str) -> None:
        self.pymux("send-keys", "-t", PANE, "-l", command)
        self.pymux("send-keys", "-t", PANE, "Enter")

    def record(self) -> None:
        self.pymux("record-session", "-t", "demo", *self._size, "-F", self._name)
        time.sleep(1)

    def type(self, text: str, wpm: int = 90) -> None:
        self.pymux("type-text", "-t", PANE, "-w", str(wpm), "-S", "1", text)

    def key(self, *names: str) -> None:
        self.pymux("send-keys", "-t", PANE, *names)

    def wait(self, pattern: str, timeout: int = 60) -> None:
        self.pymux("wait-pane", "-t", PANE, "--text", pattern, "--timeout", str(timeout))

    def settle(self) -> None:
        self.pymux("wait-pane", "-t", PANE, "--quiet", "1")

    def hold(self, seconds: int) -> None:
        """Keep the screen up for a reader."""
        self.settle()
        self.pymux("record-session", "-t", "demo", "--hold", str(seconds))
        time.sleep(seconds)

    def save(self) -> None:
        self.pymux("record-session", "-t", "demo")
        self.pymux("record-export", "-F", "asciicast", self._name)
        shutil.copyfile(self._recordings / f"{self._name}.cast", HERE / f"{self._name}.cast")


def build(terminal: Terminal) -> None:
    terminal.prepare("pynix build --file ./build.nix --attr site > /dev/null")
    terminal.record()
    terminal.type("pynix build --nom --file ./build.nix --attr site | jq .outputs\n")
    terminal.wait('"out"')
    terminal.hold(4)


def search(terminal: Terminal) -> None:
    # The first search makes the index of nixpkgs, which takes minutes.
    terminal.prepare("pynix search --file '<nixpkgs>' ripgrep > /dev/null")
    terminal.record()
    terminal.type("pynix search --file '<nixpkgs>'\n")
    terminal.wait("matches of")
    terminal.hold(2)
    terminal.type("ripgrep", wpm=40)
    terminal.wait("ripgrep-all")
    terminal.hold(3)
    terminal.key("Right")
    terminal.hold(3)
    terminal.key("Down")
    terminal.hold(3)


def language_server(terminal: Terminal) -> None:
    settings = "set completeopt=menuone,noselect,popup signcolumn=yes"
    terminal.run(f"cd ../language-server && nvim --clean -u neovim.lua -c '{settings}' configuration.nix")
    # The server evaluates the configuration, and nothing on the screen says when it is ready.
    time.sleep(25)
    terminal.record()
    terminal.type("/isContainer\n")
    terminal.hold(1)
    terminal.key("K")
    terminal.hold(5)
    terminal.key("Escape")
    terminal.type("jjjo")
    terminal.type("services.nginx.reco")
    terminal.hold(1)
    terminal.key("C-x", "C-o")
    terminal.hold(5)


#: Each scenario, with the rows of its terminal.
SCENARIOS: Final[dict[str, tuple[Callable[[Terminal], None], int]]] = {
    "build": (build, 14),
    "search": (search, 26),
    "language-server": (language_server, 26),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="*", choices=SCENARIOS, default=list(SCENARIOS), help="what to record")
    for name in parser.parse_args().scenario:
        play, rows = SCENARIOS[name]
        with tempfile.TemporaryDirectory(prefix="recording-") as directory:
            terminal = Terminal(Path(directory), name, rows)
            terminal.open()
            try:
                play(terminal)
                terminal.save()
            finally:
                terminal.close()


if __name__ == "__main__":
    main()
