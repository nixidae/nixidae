"""The names :class:`Machine <vivarium_runner.Machine>`'s grouped functions have outside their group.

Each forwards to its group, such as ``vm.units``, and warns. They go when no consumer calls one (nixidae/nixidae#2204).
"""

from __future__ import annotations

import warnings
from typing import TYPE_CHECKING

from .display import Button

if TYPE_CHECKING:
    import re
    import signal
    from pathlib import Path

    from vivarium_agent.channel import ProcessInfo, UnitInfo

    from . import ocr
    from .guest import Files, Memory, Net, Proc, Screen, Units


def _moved(new: str) -> None:
    # Not `warnings.deprecated`: this package runs on Python 3.12. The third frame is the caller's.
    warnings.warn(f"use {new}", DeprecationWarning, stacklevel=3)


class FlatNames:
    """The base of :class:`Machine <vivarium_runner.Machine>` that carries them."""

    if TYPE_CHECKING:

        @property
        def units(self) -> Units: ...
        @property
        def files(self) -> Files: ...
        @property
        def net(self) -> Net: ...
        @property
        def proc(self) -> Proc: ...
        @property
        def memory(self) -> Memory: ...
        @property
        def screen(self) -> Screen: ...

    async def unit_state(self, unit: str) -> str:
        """:meth:`units.state <vivarium_runner.guest.Units.state>`."""
        _moved("units.state")
        return await self.units.state(unit)

    async def unit_info(self, unit: str) -> dict[str, str]:
        """:meth:`units.info <vivarium_runner.guest.Units.info>`."""
        _moved("units.info")
        return await self.units.info(unit)

    async def start_unit(self, unit: str) -> None:
        """:meth:`units.start <vivarium_runner.guest.Units.start>`."""
        _moved("units.start")
        await self.units.start(unit)

    async def stop_unit(self, unit: str) -> None:
        """:meth:`units.stop <vivarium_runner.guest.Units.stop>`."""
        _moved("units.stop")
        await self.units.stop(unit)

    async def restart_unit(self, unit: str) -> None:
        """:meth:`units.restart <vivarium_runner.guest.Units.restart>`."""
        _moved("units.restart")
        await self.units.restart(unit)

    async def reload_unit(self, unit: str) -> None:
        """:meth:`units.reload <vivarium_runner.guest.Units.reload>`."""
        _moved("units.reload")
        await self.units.reload(unit)

    async def kill_unit(self, unit: str, signum: signal.Signals) -> None:
        """:meth:`units.kill <vivarium_runner.guest.Units.kill>`."""
        _moved("units.kill")
        await self.units.kill(unit, signum)

    async def daemon_reload(self) -> None:
        """:meth:`units.daemon_reload <vivarium_runner.guest.Units.daemon_reload>`."""
        _moved("units.daemon_reload")
        await self.units.daemon_reload()

    async def main_pid(self, unit: str) -> int:
        """:meth:`units.main_pid <vivarium_runner.guest.Units.main_pid>`."""
        _moved("units.main_pid")
        return await self.units.main_pid(unit)

    async def list_units(self, pattern: str = "*") -> list[UnitInfo]:
        """:meth:`units.find <vivarium_runner.guest.Units.find>`."""
        _moved("units.find")
        return await self.units.find(pattern)

    async def wait_for_unit(self, unit: str, timeout: float = 120) -> None:
        """:meth:`units.wait <vivarium_runner.guest.Units.wait>`."""
        _moved("units.wait")
        await self.units.wait(unit, timeout)

    async def journal(self, unit: str | None = None, lines: int = 50) -> str:
        """:meth:`units.journal <vivarium_runner.guest.Units.journal>`."""
        _moved("units.journal")
        return await self.units.journal(unit, lines)

    async def listening(self) -> list[int]:
        """:meth:`net.listening <vivarium_runner.guest.Net.listening>`."""
        _moved("net.listening")
        return await self.net.listening()

    async def wait_for_port(self, port: int, timeout: float = 120) -> None:
        """:meth:`net.wait_listening <vivarium_runner.guest.Net.wait_listening>`."""
        _moved("net.wait_listening")
        await self.net.wait_listening(port, timeout)

    async def processes(self) -> list[ProcessInfo]:
        """:meth:`proc.find <vivarium_runner.guest.Proc.find>`."""
        _moved("proc.find")
        return await self.proc.find()

    async def count_processes(self, pattern: str) -> int:
        """:meth:`proc.count <vivarium_runner.guest.Proc.count>`."""
        _moved("proc.count")
        return await self.proc.count(pattern)

    async def exists(self, path: str) -> bool:
        """:meth:`files.exists <vivarium_runner.guest.Files.exists>`."""
        _moved("files.exists")
        return await self.files.exists(path)

    async def read_bytes(self, path: str) -> bytes:
        """:meth:`files.read_bytes <vivarium_runner.guest.Files.read_bytes>`."""
        _moved("files.read_bytes")
        return await self.files.read_bytes(path)

    async def read_text(self, path: str) -> str:
        """:meth:`files.read_text <vivarium_runner.guest.Files.read_text>`."""
        _moved("files.read_text")
        return await self.files.read_text(path)

    async def write_bytes(self, path: str, data: bytes, mode: int = 0o644, parents: int = 0o755) -> None:
        """:meth:`files.write_bytes <vivarium_runner.guest.Files.write_bytes>`."""
        _moved("files.write_bytes")
        await self.files.write_bytes(path, data, mode, parents)

    async def write_text(self, path: str, text: str, mode: int = 0o644, parents: int = 0o755) -> None:
        """:meth:`files.write_text <vivarium_runner.guest.Files.write_text>`."""
        _moved("files.write_text")
        await self.files.write_text(path, text, mode, parents)

    async def meminfo(self) -> dict[str, int]:
        """:meth:`memory.info <vivarium_runner.guest.Memory.info>`."""
        _moved("memory.info")
        return await self.memory.info()

    def host_memory_kib(self) -> int:
        """:meth:`memory.host_kib <vivarium_runner.guest.Memory.host_kib>`."""
        _moved("memory.host_kib")
        return self.memory.host_kib()

    async def drop_caches(self) -> None:
        """:meth:`memory.drop_caches <vivarium_runner.guest.Memory.drop_caches>`."""
        _moved("memory.drop_caches")
        await self.memory.drop_caches()

    async def shrink(self, amount: str) -> None:
        """:meth:`memory.shrink <vivarium_runner.guest.Memory.shrink>`."""
        _moved("memory.shrink")
        await self.memory.shrink(amount)

    async def grow(self, amount: str) -> None:
        """:meth:`memory.grow <vivarium_runner.guest.Memory.grow>`."""
        _moved("memory.grow")
        await self.memory.grow(amount)

    @property
    def can_resize(self) -> bool:
        """:attr:`memory.can_resize <vivarium_runner.guest.Memory.can_resize>`."""
        _moved("memory.can_resize")
        return self.memory.can_resize

    @property
    def screen_size(self) -> tuple[int, int]:
        """:attr:`screen.size <vivarium_runner.guest.Screen.size>`."""
        _moved("screen.size")
        return self.screen.size

    async def screenshot(self, name: str | None = None) -> Path:
        """:meth:`screen.screenshot <vivarium_runner.guest.Screen.screenshot>`."""
        _moved("screen.screenshot")
        return await self.screen.screenshot(name)

    async def read_screen(self) -> list[ocr.Screen]:
        """:meth:`screen.read <vivarium_runner.guest.Screen.read>`."""
        _moved("screen.read")
        return await self.screen.read()

    async def screen_text(self) -> str:
        """:meth:`screen.text <vivarium_runner.guest.Screen.text>`."""
        _moved("screen.text")
        return await self.screen.text()

    async def find_text(self, pattern: str | re.Pattern[str]) -> list[ocr.Text]:
        """:meth:`screen.find <vivarium_runner.guest.Screen.find>`."""
        _moved("screen.find")
        return await self.screen.find(pattern)

    async def wait_for_text(self, pattern: str | re.Pattern[str], timeout: float = 60) -> ocr.Text:
        """:meth:`screen.wait <vivarium_runner.guest.Screen.wait>`."""
        _moved("screen.wait")
        return await self.screen.wait(pattern, timeout)

    async def send_key(self, *keys: str, delay: float = 0.01) -> None:
        """:meth:`screen.send_key <vivarium_runner.guest.Screen.send_key>`."""
        _moved("screen.send_key")
        await self.screen.send_key(*keys, delay=delay)

    async def send_chars(self, text: str, delay: float = 0.01) -> None:
        """:meth:`screen.send_chars <vivarium_runner.guest.Screen.send_chars>`."""
        _moved("screen.send_chars")
        await self.screen.send_chars(text, delay)

    async def move(self, x: int, y: int) -> None:
        """:meth:`screen.move <vivarium_runner.guest.Screen.move>`."""
        _moved("screen.move")
        await self.screen.move(x, y)

    async def press(self, button: Button | str = Button.LEFT) -> None:
        """:meth:`screen.press <vivarium_runner.guest.Screen.press>`."""
        _moved("screen.press")
        await self.screen.press(button)

    async def release(self, button: Button | str = Button.LEFT) -> None:
        """:meth:`screen.release <vivarium_runner.guest.Screen.release>`."""
        _moved("screen.release")
        await self.screen.release(button)

    async def click(self, x: int, y: int, button: Button | str = Button.LEFT, count: int = 1) -> None:
        """:meth:`screen.click <vivarium_runner.guest.Screen.click>`."""
        _moved("screen.click")
        await self.screen.click(x, y, button, count)

    async def drag(
        self, start: tuple[int, int], end: tuple[int, int], button: Button | str = Button.LEFT, steps: int = 10
    ) -> None:
        """:meth:`screen.drag <vivarium_runner.guest.Screen.drag>`."""
        _moved("screen.drag")
        await self.screen.drag(start, end, button, steps)

    async def scroll(self, x: int, y: int, clicks: int) -> None:
        """:meth:`screen.scroll <vivarium_runner.guest.Screen.scroll>`."""
        _moved("screen.scroll")
        await self.screen.scroll(x, y, clicks)

    async def click_text(
        self, pattern: str | re.Pattern[str], timeout: float = 60, button: Button | str = Button.LEFT
    ) -> ocr.Text:
        """:meth:`screen.click_text <vivarium_runner.guest.Screen.click_text>`."""
        _moved("screen.click_text")
        return await self.screen.click_text(pattern, timeout, button)
