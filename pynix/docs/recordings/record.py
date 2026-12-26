"""The scenarios of pynix's docs. ../recordings.md says how to record them."""

from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "nix" / "shared"))

from pymux_recording import Terminal, main  # noqa: E402 -- sys.path must be extended first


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


def options(terminal: Terminal) -> None:
    command = "pynix search --file '<nixpkgs/nixos>' --arg configuration ./configuration.nix --options"
    terminal.run("cd ../language-server")
    terminal.prepare(f"{command} nginx > /dev/null")
    terminal.record()
    terminal.type(f"{command}\n")
    terminal.wait("matches of")
    terminal.hold(2)
    terminal.type("nginx virtualHosts root", wpm=60)
    # The default and the example come when Nix has evaluated them.
    terminal.wait("3 matches of")
    terminal.settle(5)
    terminal.hold(5)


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


if __name__ == "__main__":
    main(
        HERE,
        {
            "build": (build, 100, 14),
            "search": (search, 100, 26),
            "options": (options, 100, 26),
            "language-server": (language_server, 100, 26),
        },
    )
