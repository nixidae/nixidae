"""``vm.screen``: the guest's screen, keyboard and pointer."""

from __future__ import annotations

import contextlib
import secrets
import shlex
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Final

import anyio

from .. import display, guestdir, ocr, picture
from ..capability import ControlError
from ..errors import MachineError
from ..picture import Position
from .answer import answer
from .files import ANSWER

if TYPE_CHECKING:
    import re
    from collections.abc import AsyncIterator, Awaitable, Callable

    from ..capability import Framebuffer, Screen as Device
    from ..machine import Machine

CAPTURE: Final = "vivarium.display.capture"
CAPTURE_WITHIN: Final = 30
"""Seconds the guest has to take a picture of itself."""
REMOVE_WITHIN: Final = 10
HEADER_ROOM: Final = 64
"""Bytes a picture's file may hold beside its pixels."""


@dataclass(frozen=True, slots=True)
class Shot:
    """A picture of a guest's screen, from :meth:`Screen.shot`."""

    vm: Machine
    path: Path
    view: picture.View
    """What the picture shows, and how large."""

    def at(self, x: float, y: float) -> tuple[int, int]:
        """The screen's pixel under the picture's pixel (*x*, *y*).

        For any function that takes screen pixels::

            await vm.touch.swipe(shot.at(270, 900), shot.at(270, 200))
        """
        return self.vm.screen.at(self.view, x, y)

    async def tap(self, x: float, y: float, count: int = 1) -> None:
        """Tap what the picture shows at (*x*, *y*)."""
        await self.vm.touch.tap(*self.at(x, y), count=count)

    async def click(self, x: float, y: float, button: display.Button | str = display.Button.LEFT) -> None:
        """Click what the picture shows at (*x*, *y*)."""
        await self.vm.screen.click(*self.at(x, y), button=button)


@dataclass(frozen=True, slots=True)
class Screen:
    """A guest's screen, keyboard and pointer: ``vm.screen``. A QEMU guest with ``vivarium.display.enable`` has them.

    Through QEMU's monitor, so they work whatever the guest runs: a getty, X, a Wayland compositor, another operating
    system. Only with ``vivarium.display.capture`` does the guest take the pictures. Coordinates are screen pixels,
    (0, 0) top left, the same ones :meth:`find` boxes.

    All of it is what a person who holds the device sees. After :meth:`Motion.turn <vivarium_runner.Motion.turn>` puts
    a phone on its side, the pictures are wide, :attr:`size` is too, and (0, 0) is that person's top left.
    """

    vm: Machine

    @property
    def size(self) -> tuple[int, int]:
        """Width and height of this guest's screen, in pixels, the way it is held."""
        return self.position.seen(self._panel)

    @property
    def position(self) -> Position:
        """How the device is held."""
        return self._screen().held.position

    @property
    def _panel(self) -> tuple[int, int]:
        screen = self._screen()
        return screen.width, screen.height

    def turn(self, position: Position | str) -> None:
        """Look at the screen as a person who holds it in *position* does, from now on.

        :meth:`Motion.turn <vivarium_runner.Motion.turn>` does this too. Alone it is for a desktop that was told to turn
        its picture, as for a monitor on its side. Nothing changes in the guest.
        """
        self._screen().held.position = Position(position)

    def at(self, view: picture.View | str, x: float, y: float) -> tuple[int, int]:
        """The screen's pixel under pixel (*x*, *y*) of the picture whose *view* this is.

        A picture from before a turn shows another screen than the one there now, so that is an error.
        """
        if isinstance(view, str):
            view = picture.View.parse(view)
        if view.turn is not self.position:
            raise MachineError(
                f"[{self.vm.name}] that picture shows the device held {view.turn}, and it is {self.position} now: "
                "take another one"
            )
        return view.at(x, y)

    def _screen(self) -> Device:
        if (screen := self.vm.controls.screen) is None:
            raise MachineError(
                f"[{self.vm.name}] has no screen: set `vivarium.display.enable = true`, "
                f'which needs `vivarium.backend = "qemu"` (this guest is {self.vm.spec.backend})'
            )
        return screen

    async def _on_screen[T](self, call: Callable[[Framebuffer], Awaitable[T]]) -> T:
        device = self._screen().device
        try:
            return await call(device)
        except ControlError as error:
            raise MachineError(f"[{self.vm.name}] {error}") from error

    async def _point(self, events: list[display.InputEvent]) -> None:
        if not self._screen().pointer:
            raise MachineError(f"[{self.vm.name}] has no pointer: set `vivarium.display.pointer = true`")
        await self._on_screen(lambda device: device.input(events, pointer=True))

    async def screenshot(self, name: str | None = None) -> Path:
        """Save the screen as PNG and return where.

        Into this guest's artifacts, under ``screenshots/``, so it is kept
        with the run's evidence. *name* without a suffix gets ``.png``;
        none numbers them in order.
        """
        return await self._save(name, picture.View.of(self.size, turn=self.position))

    async def shot(
        self,
        name: str | None = None,
        *,
        scale: float | None = None,
        max_edge: int | None = None,
        region: picture.Region | None = None,
    ) -> Shot:
        """A picture that costs an AI agent less, and takes its coordinates back.

        *max_edge* makes the longer side at most that many pixels, and *scale* multiplies both. *region* is the part to
        show, as left, top, width and height in screen pixels: small text is best read there at full size. The file is
        where :meth:`screenshot` puts it.
        """
        view = picture.View.of(self.size, scale, max_edge, region, self.position)
        return Shot(self.vm, await self._save(name, view), view)

    async def _save(self, name: str | None, view: picture.View) -> Path:
        base = self.vm.artifacts or self.vm.rundir
        if base is None or self.vm.rundir is None:
            raise MachineError(f"[{self.vm.name}] is not running")
        if name is None:
            name = f"{len(list((base / 'screenshots').glob('*.png'))):03d}"
        path = PurePath("screenshots", name if "." in name else f"{name}.png")
        # Not QEMU's screendump into the artifacts: it follows a symlink the guest made there.
        with tempfile.TemporaryDirectory(dir=self.vm.rundir) as scratch:
            staged = Path(scratch) / "shot"
            whole = view == picture.View.of(view.turn.seen(self._panel), turn=view.turn)
            await self._dump(staged, whole, view.turn)
            data = staged.read_bytes() if whole else await self._resampled(staged, view)
            try:
                return guestdir.write_file(base, path, data)
            except guestdir.GuestPathError as error:
                raise MachineError(f"[{self.vm.name}] {error}") from error

    async def _dump(self, path: Path, png: bool, held: Position) -> None:
        """The whole screen now, as PNG or as PPM, as one who has it *held* so sees it.

        By QEMU, or by the guest's ``vivarium.display.capture``.
        """
        capture = self._screen().capture
        if capture is None and held is Position.NORMAL:
            await self._on_screen(lambda device: device.screendump(path, png=png))
            return
        if capture is None:
            await self._on_screen(lambda device: device.screendump(path, png=False))
            turned = True
        else:
            ppm, size = await self._captured(capture, held)
            path.write_bytes(ppm)
            # A desktop that turned its picture gives it upright.
            turned = size != held.seen(self._panel)
        if turned:
            path.write_bytes(await self._magick(path, "-rotate", str(held.clockwise), "+repage"))
        if png:
            path.write_bytes(await anyio.to_thread.run_sync(picture.png, path.read_bytes()))

    async def _captured(self, capture: tuple[str, ...], held: Position) -> tuple[bytes, tuple[int, int]]:
        """The picture that the guest's command *capture* takes, and its size."""
        there = f"/run/vivarium-screen-{secrets.token_hex(8)}.ppm"
        width, height = self._panel
        try:
            done = await self.vm.execute(shlex.join([*capture, there]), timeout=CAPTURE_WITHIN, label=CAPTURE)
            if done.returncode != 0:
                raise MachineError(f"[{self.vm.name}] `{CAPTURE}` failed (exit {done.returncode}): {done.stderr}")
            # The names of these two calls hold no path, which is a new one each time: the report groups by name.
            told = await answer(
                self.vm, f"stat {CAPTURE}'s picture", lambda agent: agent.file_info(there, True), ANSWER
            )
            if told["size"] > width * height * 3 + HEADER_ROOM:
                raise MachineError(f"[{self.vm.name}] `{CAPTURE}` wrote {told['size']} bytes for {width}x{height}")
            data = await answer(self.vm, f"read {CAPTURE}'s picture", lambda agent: agent.read_file(there), ANSWER)
            return picture.checked(data, self._panel, held.seen(self._panel))
        except ValueError as error:
            raise MachineError(f"[{self.vm.name}] `{CAPTURE}` wrote {error}") from error
        finally:
            # A guest that is gone has no file to remove, and its first error is the one to show.
            with anyio.move_on_after(REMOVE_WITHIN, shield=True), contextlib.suppress(MachineError):
                await self.vm.files.remove(there)

    async def _resampled(self, ppm: Path, view: picture.View) -> bytes:
        return await anyio.to_thread.run_sync(picture.png, await self._magick(ppm, *view.resample))

    async def _magick(self, ppm: Path, *arguments: str) -> bytes:
        """What ImageMagick makes of *ppm* with *arguments*, as PPM."""
        tools = self._screen().ocr
        if tools is None:
            raise MachineError(f"[{self.vm.name}] has no ImageMagick: it has no `vivarium.display`")
        try:
            return await ocr.run(str(tools[1]), f"ppm:{ppm}", *arguments, "-depth", "8", "ppm:-")
        except ocr.OcrError as error:
            raise MachineError(f"[{self.vm.name}] {error}") from error

    @asynccontextmanager
    async def _frame(self) -> AsyncIterator[tuple[Path, Path, Path]]:
        """The screen now, as PPM, with the tools that read it."""
        screen = self.vm.controls.screen
        tools = None if screen is None else screen.ocr
        if tools is None or self.vm.rundir is None:
            raise MachineError(f"[{self.vm.name}] has no OCR: it has no `vivarium.display`")
        with tempfile.TemporaryDirectory(dir=self.vm.rundir) as scratch:
            ppm = Path(scratch) / "screen.ppm"
            await self._dump(ppm, png=False, held=self.position)
            try:
                yield ppm, *tools
            except ocr.OcrError as error:
                raise MachineError(f"[{self.vm.name}] {error}") from error

    async def read(self) -> list[ocr.Screen]:
        """The screen through OCR: one reading per variant, each word boxed.

        The raw screenshot first, then nixos-test's two preprocessed ones. A
        reading that takes longer than 30 s ends with no words.
        Most callers want :meth:`text`, :meth:`find` or :meth:`wait` instead.
        """
        async with self._frame() as (ppm, tesseract, magick):
            return await ocr.read(ppm, tesseract, magick)

    async def text(self) -> str:
        """What the screen says, as OCR reads the screenshot unprocessed."""
        async with self._frame() as (ppm, tesseract, _):
            return (await ocr.raw(ppm, tesseract)).text

    async def find(self, pattern: str | re.Pattern[str]) -> list[ocr.Text]:
        """Where *pattern* is on the screen now, in the first reading that
        has it. Empty if no reading does."""
        return await self._find(pattern, [])

    async def _find(self, pattern: str | re.Pattern[str], read: list[ocr.Screen]) -> list[ocr.Text]:
        """:meth:`find`, which puts each reading of this frame into *read* as it ends."""
        async with self._frame() as (ppm, tesseract, magick):
            read[:] = [await ocr.raw(ppm, tesseract)]
            if found := read[0].find(pattern):
                return found
            read += await ocr.processed(ppm, tesseract, magick)
        return next((found for screen in read[1:] if (found := screen.find(pattern))), [])

    async def wait(self, pattern: str | re.Pattern[str], timeout: float = 60) -> ocr.Text:
        """Wait until *pattern* is on the screen; return where it is.

        On timeout the error carries every reading of the last screen and
        a screenshot of it, because OCR misreads and the reason is usually
        visible in what it read instead.
        """
        read: list[ocr.Screen] = []
        dark: MachineError | None = None
        with self.vm.recorder.waiting(self.vm.name, f"text {pattern!s}"):
            # Around the readings too: one can take longer than the whole wait.
            with anyio.move_on_after(timeout):
                while True:
                    try:
                        if found := await self._find(pattern, read):
                            return found[0]
                        dark = None
                    except MachineError as error:
                        # The guest's own pictures start with its compositor.
                        if self._screen().capture is None:
                            raise
                        dark = error
                    await anyio.sleep(0.5)
            if dark is not None:
                raise dark
            try:
                shot = str(await self.screenshot())
            except MachineError as error:
                shot = f"no screenshot: {error}"
            told = "\n".join(
                f"--- {screen.picture} picture{f', given up after {ocr.READ_WITHIN} s' if screen.gave_up else ''}\n{screen.text}"
                for screen in read
            )
            raise MachineError(
                f"[{self.vm.name}] timed out waiting for {pattern!s} on the screen ({shot}); OCR read:\n"
                + (told or "nothing: no reading ended in time")
            )

    async def send_key(self, *keys: str, delay: float = 0.01) -> None:
        """Press and release each of *keys* in turn.

        QEMU's ``sendkey`` names, ``-`` joining a chord: ``"ret"``,
        ``"ctrl-alt-f2"``, ``"shift-tab"``, ``"meta_l-d"``.
        """
        for key in keys:
            await self._on_screen(lambda device, key=key: device.sendkey(key))
            await anyio.sleep(delay)

    async def send_chars(self, text: str, delay: float = 0.01) -> None:
        r"""Type *text* on a US layout; ``"\n"`` is Enter."""
        await self.send_key(*(display.key_for(char) for char in text), delay=delay)

    async def move(self, x: int, y: int) -> None:
        """Put the pointer on pixel (*x*, *y*)."""
        across, down = self.position.on_panel((x, y), self._panel)
        await self._point(display.move_events(round(across), round(down), *self._panel))

    async def press(self, button: display.Button | str = display.Button.LEFT) -> None:
        """Hold a pointer button down, where the pointer is."""
        await self._point(display.button_events(display.Button(button), True))

    async def release(self, button: display.Button | str = display.Button.LEFT) -> None:
        """Let a pointer button go."""
        await self._point(display.button_events(display.Button(button), False))

    async def click(self, x: int, y: int, button: display.Button | str = display.Button.LEFT, count: int = 1) -> None:
        """Click at (*x*, *y*); *count* 2 is a double click."""
        await self.move(x, y)
        for _ in range(count):
            await self.press(button)
            await self.release(button)
            await anyio.sleep(0.05)

    async def drag(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        button: display.Button | str = display.Button.LEFT,
        steps: int = 10,
    ) -> None:
        """Press at *start*, move to *end* in *steps*, release."""
        await self.move(*start)
        await self.press(button)
        for step in range(1, steps + 1):
            await self.move(
                round(start[0] + (end[0] - start[0]) * step / steps),
                round(start[1] + (end[1] - start[1]) * step / steps),
            )
            await anyio.sleep(0.01)
        await self.release(button)

    async def scroll(self, x: int, y: int, clicks: int) -> None:
        """Turn the wheel at (*x*, *y*): positive scrolls down."""
        button = display.Button.WHEEL_DOWN if clicks > 0 else display.Button.WHEEL_UP
        await self.move(x, y)
        for _ in range(abs(clicks)):
            await self.press(button)
            await self.release(button)

    async def click_text(
        self,
        pattern: str | re.Pattern[str],
        timeout: float = 60,
        button: display.Button | str = display.Button.LEFT,
    ) -> ocr.Text:
        """Wait for *pattern* on the screen and click its middle."""
        found = await self.wait(pattern, timeout)
        await self.click(*found.center, button=button)
        return found
