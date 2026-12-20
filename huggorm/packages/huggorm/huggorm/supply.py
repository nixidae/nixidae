"""
What a server passes for a ``@supplied`` parameter: one object per
principal and class, built from a directory of that principal's own.

A principal is who a connection logged in as: ``key-<SHA-256 of the
public key>`` on the SSH listener, ``uid-<uid>`` on the Unix socket and
on stdio, which admit only the server's own user. The two prefixes
keep a key from ever naming a user's directory.

The objects live as long as the process. Each holds only an index of
its directory, and the directory, not the object, holds the bytes.
"""

from __future__ import annotations

import enum
import hashlib
import os
import pathlib
from dataclasses import dataclass, field
from typing import Any, Final

from huggorm_generated._classes import SUPPLIED

#: Per principal, so the disk a server may use is this times the
#: number of principals it has served.
DEFAULT_BUDGET: Final = 4 << 30


class Root(enum.Enum):
    """The directory a server picks itself, where it runs: a client's
    :func:`default_root` names the client's own home, not the server's."""

    DEFAULT = "default"


def default_root() -> pathlib.Path:
    """``$STATE_DIRECTORY`` (systemd's ``StateDirectory=``), else the XDG
    state directory, with ``huggorm/contents`` under it."""
    if state := os.environ.get("STATE_DIRECTORY"):
        return pathlib.Path(state.split(":")[0]) / "huggorm" / "contents"
    xdg = os.environ.get("XDG_STATE_HOME") or str(pathlib.Path.home() / ".local" / "state")
    return pathlib.Path(xdg) / "huggorm" / "contents"


def key_principal(public_key: bytes) -> str:
    """The principal of a login with the public key whose wire form is *public_key*."""
    return f"key-{hashlib.sha256(public_key).hexdigest()}"


def own_principal() -> str:
    """The principal of a connection the server's own user made."""
    return f"uid-{os.geteuid()}"


@dataclass
class Supplies:
    """One object per (class, principal), built at first ask.

    Building one does no I/O: a ``@supplied`` class reads its directory
    at first use, on the thread of the state that uses it."""

    root: pathlib.Path
    budget: int = DEFAULT_BUDGET
    # Any: a @supplied binding object. Read and written on the event loop only.
    _made: dict[tuple[str, str], Any] = field(default_factory=dict)

    @property
    def principals(self) -> frozenset[str]:
        """Every principal this has built an object for."""
        return frozenset(principal for _, principal in self._made)

    def of(self, cls: str, principal: str) -> Any:  # Any: a @supplied binding object
        made = self._made.get((cls, principal))
        if made is None:
            made = SUPPLIED[cls](self.root / principal / cls, self.budget)
            self._made[cls, principal] = made
        return made
