"""
What a server process sets up before it serves: its Nix settings, its
nix.conf, its overlay namespace, its sweep TTL, its callbacks and
where it keeps file contents.

One typed value for every way a server starts. :meth:`argv` renders it as
the command line takes it, for a server in a process of its own or
over SSH; a :mod:`multiprocessing` child takes the value itself.
"""

from __future__ import annotations

import os
import pathlib
from collections.abc import Mapping
from dataclasses import dataclass, field

from . import namespace
from .namespace import TEMPORARY, Temporary
from .supply import DEFAULT_BUDGET, Root, Supplies, default_root

#: How long a silent connection lives before the server sweeps it.
DEFAULT_TTL = 120.0

#: How many connections one SSH principal holds open at once.
DEFAULT_CONNECTION_LIMIT = 128


@dataclass(frozen=True, slots=True)
class SshListen:
    """Where a server listens on SSH itself (:mod:`huggorm.ssh_server`), and
    whom it admits: the keys in *authorized_keys*, read at each
    connection. A host key that does not exist yet is made at
    *host_key*.

    *connection_limit* bounds the sessions that one key holds open at
    once, and its SSH connections likewise: each costs the server memory
    and a descriptor, and all principals share both."""

    host: str
    port: int
    host_key: pathlib.Path
    authorized_keys: pathlib.Path
    connection_limit: int = DEFAULT_CONNECTION_LIMIT

    def __post_init__(self) -> None:
        if self.connection_limit < 1:
            raise ValueError(f"a connection limit is at least 1, not {self.connection_limit}")


@dataclass(frozen=True, slots=True)
class ServerOptions:
    #: Process settings, set as ``nix --option`` does, after everything
    #: else.
    settings: Mapping[str, str] = field(default_factory=dict)
    #: Read nix.conf and NIX_CONFIG as nix does. Without it the server
    #: has Nix's built-in defaults, and *settings* says what differs.
    load_config: bool = False
    #: Serve in a user namespace over an overlay store laid out under
    #: this directory (nixidae/nixidae#1060). :meth:`overlay_namespace`
    #: gives the store a client opens there. :data:`TEMPORARY` asks
    #: :mod:`huggorm.worker` for a root of its own, made on this host, which
    #: goes when the worker ends (nixidae/nixidae#1066).
    overlay: str | os.PathLike[str] | Temporary | None = None
    #: The server holds the temporary root *overlay* and removes it at
    #: exit. :mod:`huggorm.worker` sets it for :data:`TEMPORARY`.
    remove_overlay: bool = False
    #: The overlay's lower store.
    lower_store: str = "daemon"
    #: The directory of the lower store's paths. It must hold the
    #: server's own closure: the overlay hides the rest of /nix/store.
    lower_dir: str = namespace.STORE_DIR
    ttl: float = DEFAULT_TTL
    #: Let a client hand over objects the server calls back, such as a
    #: :class:`SourceAccessor` (nixidae/nixidae#738). EXPERIMENTAL, and unsafe
    #: for a state that several clients share.
    callbacks: bool = False
    #: Keep the file contents each principal's states read on disk,
    #: under this directory: :attr:`Root.DEFAULT` is :func:`supply.default_root`
    #: where the server runs. None keeps each state's in memory.
    contents: pathlib.Path | Root | None = Root.DEFAULT
    #: Bytes kept per principal.
    contents_budget: int = DEFAULT_BUDGET

    def supplies(self) -> Supplies | None:
        """What the server passes for each principal, or None. Call it
        where the server runs."""
        match self.contents:
            case None:
                return None
            case Root.DEFAULT:
                return Supplies(default_root(), self.contents_budget)
            case pathlib.Path() as root:
                return Supplies(root, self.contents_budget)

    def overlay_namespace(self) -> namespace.OverlayNamespace | None:
        """The overlay the server enters, or None without one."""
        if self.overlay is None:
            return None
        if self.overlay is TEMPORARY:
            raise ValueError("a TEMPORARY overlay has no layout until huggorm.worker makes its root")
        return namespace.OverlayNamespace.under(self.overlay, lower_store=self.lower_store, lower_dir=self.lower_dir)

    def argv(self) -> list[str]:
        """These options as :mod:`huggorm.server` takes them, after its
        positional ``PATH`` or ``--stdio``."""
        arguments = ["--ttl", repr(self.ttl)]
        if self.load_config:
            arguments.append("--load-config")
        if self.overlay is TEMPORARY:
            raise ValueError("a TEMPORARY overlay has no command line until huggorm.worker makes its root")
        if self.overlay is not None:
            arguments += [
                "--overlay",
                os.fspath(self.overlay),
                "--lower-store",
                self.lower_store,
                "--lower-dir",
                self.lower_dir,
            ]
        if self.remove_overlay:
            arguments.append("--remove-overlay")
        if self.callbacks:
            arguments.append("--experimental-callbacks")
        if self.contents is None:
            arguments.append("--no-contents")
        elif isinstance(self.contents, pathlib.Path):
            arguments += ["--contents-dir", os.fspath(self.contents)]
        if self.contents_budget != DEFAULT_BUDGET:
            arguments += ["--contents-budget", str(self.contents_budget)]
        for name, value in self.settings.items():
            arguments += ["--option", name, value]
        return arguments
