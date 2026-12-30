"""A QEMU guest's start, stop, balloon, screen and input devices, over the monitor.

The protocol is QEMU's own ``qemu.qmp``, which the QEMU project ships and
nixpkgs packages: it does the greeting, the capabilities handshake, the
difference between an event and a reply, and the errors. What is here is
only the part that is ours. One client for everything: QEMU's ``-qmp``
socket takes one connection at a time.

See ``vm.memory`` and ``vm.screen``.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path
from typing import Final, cast

import anyio
from qemu.qmp import EventListener, QMPClient, QMPError, Runstate

from .capability import ControlError
from .display import InputEvent

__all__ = ["SCREEN", "Qmp", "QmpError"]

SCREEN: Final = "screen"
"""The id of a guest's display device, which its pointer is bound to."""


class QmpError(ControlError):
    """QEMU refused a command, or the monitor failed: the library's error, as a `ControlError`."""


class Qmp:
    """One guest's monitor. Not connected until a command needs it."""

    #: How close to the target counts as arrived. The guest inflates in
    #: whole pages and stops when it has enough, so it lands near the
    #: number rather than on it.
    SLACK = 8 * 1024 * 1024

    #: How long the guest may sit still before this stops waiting for it.
    #: A guest inflating a balloon pauses while it reclaims, so a short
    #: value reads a pause as an arrival: measured, 3.0 gave up at 189 MiB
    #: of a 256 MiB request that 5.0 completes.
    STALL = 5.0

    def __init__(self, path: Path) -> None:
        self.path = path
        self._client: QMPClient | None = None
        # Two first calls at once would open two connections, and the
        # socket serves one at a time.
        self._connecting = anyio.Lock()
        self._shutdowns: EventListener | None = None

    async def _connected(self) -> QMPClient:
        async with self._connecting:
            if self._client is None:
                client = QMPClient("vivarium-runner")
                try:
                    await client.connect(str(self.path))
                except QMPError as error:
                    raise QmpError(str(error)) from error
                self._client = client
            return self._client

    async def _execute(self, command: str, arguments: Mapping[str, object] | None = None) -> object:
        client = await self._connected()
        try:
            return await client.execute(command, arguments)
        except QMPError as error:
            raise QmpError(str(error)) from error

    async def run(self) -> None:
        """Listen for the guest's SHUTDOWN, then start its CPUs.

        QEMU starts the guest stopped (`-S`), so no reset comes before the
        listener does.
        """
        client = await self._connected()
        self._shutdowns = EventListener("SHUTDOWN")
        client.register_listener(self._shutdowns)
        await self._execute("cont")

    async def shutdown_cause(self, timeout: float = 5.0) -> str | None:
        """Why QEMU stopped the guest: its `ShutdownCause`, such as `guest-reset`.

        For a QEMU that has exited. QEMU sends every event before it
        closes the monitor, so the client has them all once it sees the
        close. None when QEMU sent no SHUTDOWN, as when it was killed, or
        when `run` did not start the guest.
        """
        client, shutdowns = self._client, self._shutdowns
        if client is None or shutdowns is None:
            return None
        with anyio.move_on_after(timeout):
            while client.runstate == Runstate.RUNNING:
                await client.runstate_changed()
        if not shutdowns.history:
            return None
        # qemu.qmp types a message's fields as `object`; QEMU's SHUTDOWN is `{"guest": bool, "reason": str}`.
        data = cast("dict[str, object]", shutdowns.history[-1]["data"])
        return str(data["reason"])

    async def close(self) -> None:
        if self._client is not None:
            client, self._client = self._client, None
            try:
                await client.disconnect()
            except QMPError as error:
                raise QmpError(str(error)) from error

    async def screendump(self, path: Path, png: bool = True) -> None:
        """Write the screen to *path*, PNG or PPM. QEMU writes the file."""
        await self._execute("screendump", {"filename": str(path), "format": "png" if png else "ppm"})

    async def sendkey(self, keys: str) -> None:
        """Press and release *keys*, in the monitor's ``sendkey`` syntax.

        Through the human monitor, not ``send-key``: it takes nixos-test's
        spelling as is, ``ctrl-alt-delete`` and the ``0x0C`` scancodes in
        its character table alike, and holds the keys 100 ms.
        """
        reply = await self._execute("human-monitor-command", {"command-line": f"sendkey {keys}"})
        if reply:
            raise QmpError(f"sendkey {keys}: {reply}")

    async def input(self, events: list[InputEvent], pointer: bool = False) -> None:
        """Send ``input-send-event`` events, as one batch.

        QEMU gives an event to the device whose driver started last, unless it names a console a device is bound to.
        The pointer is bound to the screen, so its buttons never reach the touchscreen or the relative mouse, nor
        theirs the pointer. Those two are bound to nothing, so a guest has one of them at most.
        """
        await self._execute("input-send-event", {"events": events} | ({"device": SCREEN} if pointer else {}))

    async def _actual(self) -> int:
        # qemu.qmp returns `object`; QEMU's query-balloon reply is `{"actual": int, ...}`.
        reply = cast("dict[str, int]", await self._execute("query-balloon"))
        return int(reply["actual"])

    async def balloon(self, delta: int, timeout: float = 60.0) -> None:
        """Move the guest's memory target by *delta* bytes, and wait.

        ``query-balloon`` reports what the guest has now, which is what
        makes a relative move possible at all: QEMU's ``balloon`` command
        takes the target size and nothing else.

        **And returns immediately.** It asks the guest, and the guest
        inflates over the following seconds -- so a caller that reads
        ``MemFree`` straight afterwards sees nothing move. Measured: 0 of
        256 MiB. This waits for the guest to arrive.

        Asking for more than the guest booted with is not an error and
        does nothing: QEMU clamps the target to ``-m``, which is the same
        limit UML's console has. That is also why waiting has to give up
        quietly rather than raise -- the guest is already where it can be.
        """
        with anyio.fail_after(timeout):
            await self._connected()
        actual = await self._actual()
        target = max(0, actual + delta)
        await self._execute("balloon", {"value": target})

        deadline = time.monotonic() + timeout
        last, moved_at = actual, time.monotonic()
        while time.monotonic() < deadline:
            await anyio.sleep(0.2)
            now = await self._actual()
            if abs(now - target) <= self.SLACK:
                return
            if now != last:
                last, moved_at = now, time.monotonic()
            elif time.monotonic() - moved_at > self.STALL:
                # It has stopped short and is not coming: the target was
                # above `-m`, or the guest cannot free any more. Either
                # way the caller measures what happened rather than being
                # told it worked.
                return
