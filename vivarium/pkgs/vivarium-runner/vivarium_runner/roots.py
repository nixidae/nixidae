"""Store paths a run keeps alive while it runs.

A garbage collection on the host deletes a path that no root reaches,
also while a guest reads it: the guest's store is the host's. A run
reads its spec once and boots a template's image long after
(nixidae/nixidae#1511), and a switch or a ``give`` puts paths into a
live guest that the spec does not name (nixidae/nixidae#2261).

The root is the path, held open. Nix and pynixd count each file and
directory a process holds open as a runtime root, and keep its closure.
The root ends with the process, however it ends, and leaves nothing to
clean up. A path in an argument list is no root.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


def _open_itself(path: Path) -> int:
    """*path* open, a symlink as the link: a store path can be one."""
    if sys.platform == "darwin":
        return os.open(path, os.O_RDONLY | os.O_SYMLINK | os.O_CLOEXEC)
    return os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)


class Roots:
    """The paths this process holds open, so their closures stay in the store."""

    def __init__(self) -> None:
        self._held: dict[Path, int] = {}

    def hold(self, path: Path) -> None:
        """Keep what *path* names, through links, and its closure, until :meth:`close` or the process ends."""
        self._hold(path.resolve())

    def hold_paths(self, paths: Iterable[str]) -> None:
        """Keep each store path of *paths* and its closure, as :meth:`hold` does. One descriptor each."""
        for path in paths:
            self._hold(Path(path))

    def _hold(self, path: Path) -> None:
        if path not in self._held:
            self._held[path] = _open_itself(path)

    def outlive_exec(self) -> None:
        """Keep what is held across this process's ``execv``, for as long as the new program runs."""
        for fd in self._held.values():
            os.set_inheritable(fd, True)

    @property
    def held(self) -> list[Path]:
        return sorted(self._held)

    def close(self) -> None:
        for fd in self._held.values():
            os.close(fd)
        self._held.clear()
