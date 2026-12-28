"""The limit on a whole run: its clock, its end, and the watchdog behind it.

Two ends, because the first needs the event loop. At the limit the run is
stopped as ``ctl stop`` stops it, evidence and teardown included. A phase
script that blocks the loop, or a sync pytest test that never returns,
holds that back for ever. So a thread waits `GRACE` seconds more, and then
ends the process without the loop's help.
"""

from __future__ import annotations

import contextlib
import math
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

import anyio

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

GRACE: Final = 60.0
"""Seconds after the limit, or after the last phase, until the watchdog ends the run."""


@dataclass(slots=True)
class Clock:
    """The time a run has left. Stopped while a person holds the run."""

    limit: float
    used: float = 0.0
    since: float | None = None
    """When it last started; `None` while it is stopped."""

    def start(self, now: float) -> None:
        if self.since is None:
            self.since = now

    def stop(self, now: float) -> None:
        if self.since is not None:
            self.used += now - self.since
            self.since = None

    def left(self, now: float) -> float:
        """Seconds until the limit; infinite while the clock is stopped."""
        if self.since is None:
            return math.inf
        return self.limit - self.used - (now - self.since)


class RunLimit:
    """One run's limit, for the drive that owns it.

    *hung* runs on the watchdog's own thread, at most once, when the run
    has not closed this in time. It must not touch the event loop.
    """

    def __init__(self, seconds: float, hung: Callable[[], None], *, grace: float = GRACE) -> None:
        self.seconds = seconds
        self._hung = hung
        self._grace = grace
        self._clock = Clock(seconds)
        self._changed = anyio.Event()
        # Guards the clock and the two fields below it, which the thread reads.
        self._condition = threading.Condition()
        self._finished: float | None = None
        self._closed = False

    def _moved(self) -> None:
        self._condition.notify_all()
        self._changed.set()
        self._changed = anyio.Event()

    @contextlib.contextmanager
    def running(self) -> Iterator[None]:
        """The clock and the watchdog, while the block runs."""
        with self._condition:
            self._clock.start(time.monotonic())
            self._moved()
        threading.Thread(target=self._watch, name="vivarium-limit", daemon=True).start()
        try:
            yield
        finally:
            with self._condition:
                self._closed = True
                self._moved()

    @contextlib.contextmanager
    def held(self) -> Iterator[None]:
        """A pause: the clock stands still while the block runs."""
        with self._condition:
            self._clock.stop(time.monotonic())
            self._moved()
        try:
            yield
        finally:
            with self._condition:
                if self._finished is None:
                    self._clock.start(time.monotonic())
                self._moved()

    def finish(self) -> None:
        """No phase is left: the limit no longer applies. What remains,
        the evidence and the teardown, has the grace."""
        with self._condition:
            now = time.monotonic()
            self._clock.stop(now)
            if self._finished is None:
                self._finished = now
            self._moved()

    async def expired(self) -> None:
        """Return when the run has used its limit; never after `finish`."""
        while True:
            changed = self._changed
            with self._condition:
                left = self._clock.left(time.monotonic())
            if left <= 0:
                return
            with anyio.move_on_after(left):
                await changed.wait()

    def _patience(self, now: float) -> float:
        """Seconds until the watchdog acts."""
        if self._finished is not None:
            return self._finished + self._grace - now
        return self._clock.left(now) + self._grace

    def _watch(self) -> None:
        with self._condition:
            while not self._closed:
                left = self._patience(time.monotonic())
                if left <= 0:
                    break
                self._condition.wait(None if left == math.inf else left)
            else:
                return
        self._hung()
