"""Takes the pictures of the site, as SVG files in ``docs/pictures/``.

Run it from ``modiff/`` after a change to what the TUI shows::

    nix-shell --run 'python docs/pictures.py'
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final

import anyio
import huggorm
from textual.pilot import Pilot
from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from modiff.app import DrvRow, EditScreen, InputRow, ModiffApp, TreeData
from modiff.engine import EngineThread, nixos_source
from modiff.model import Edit

PICTURES: Final = Path(__file__).parent / "pictures"
SETTLE: Final = 120
SIZE: Final = (132, 34)
EDIT: Final = Edit(("services", "openssh", "enable"), "true")

type Node = TreeNode[TreeData]


async def settled(app: ModiffApp, pilot: Pilot[None]) -> None:
    await pilot.pause()
    with anyio.fail_after(SETTLE):
        await app.settled.wait()
    await pilot.pause()


async def drained(app: ModiffApp, pilot: Pilot[None]) -> None:
    """Waits for the detail pane: the engine runs one job at a time."""
    await pilot.pause()
    future = app.engine.submit(lambda _: None)
    with anyio.fail_after(SETTLE):
        await anyio.to_thread.run_sync(lambda: future.result())
    await pilot.pause()


async def select(app: ModiffApp, pilot: Pilot[None], wanted: Callable[[TreeData], bool], parent: Node) -> Node:
    """Opens ``parent`` and moves the cursor to the first child that is ``wanted``."""
    parent.expand()
    await pilot.pause()
    node = next(node for node in parent.children if node.data is not None and wanted(node.data))
    cascade: Tree[TreeData] = app.query_one("#cascade", Tree)
    cascade.move_cursor(node)
    cascade.scroll_to_node(node, animate=False)
    await drained(app, pilot)
    return node


def is_option(path: str) -> Callable[[TreeData], bool]:
    return lambda data: isinstance(data, tuple) and ".".join(data[0].option) == path


def is_derivation(name: str) -> Callable[[TreeData], bool]:
    return lambda data: isinstance(data, DrvRow) and data.change is not None and data.change.name == name


async def main() -> None:
    PICTURES.mkdir(exist_ok=True)

    def take(app: ModiffApp, name: str) -> None:
        (PICTURES / f"{name}.svg").write_text(app.export_screenshot(title="modiff"))

    huggorm.load_config()
    app = ModiffApp(EngineThread(nixos_source(None, "<nixpkgs>")), [])
    async with app.run_test(size=SIZE) as pilot:
        await settled(app, pilot)
        await drained(app, pilot)
        await pilot.press("a")
        await pilot.press(*".".join(EDIT.path))
        await pilot.press("tab", *EDIT.expr)
        await drained(app, pilot)
        if not isinstance(app.screen, EditScreen):
            raise TypeError(f"expected the edit dialog, got {app.screen}")
        take(app, "edit")
        await pilot.press("enter")
        await settled(app, pilot)

        root: Node = app.query_one("#cascade", Tree).root
        await select(app, pilot, is_option("networking.firewall.allowedTCPPorts"), root)
        take(app, "cascade")

        derivations = await select(app, pilot, lambda data: isinstance(data, DrvRow), root)
        etc = await select(app, pilot, is_derivation("etc"), derivations)
        await select(app, pilot, lambda data: isinstance(data, InputRow), etc)
        app.query_one("#cascade", Tree).move_cursor(etc)
        await drained(app, pilot)
        take(app, "derivation")


if __name__ == "__main__":
    anyio.run(main)
