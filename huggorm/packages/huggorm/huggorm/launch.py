"""
A server for one session: start it, connect, and stop it with the block::

    async with huggorm.worker() as session:
        state = await session.eval(await session.store())

:func:`worker`\\ ``(options, via=...)`` takes the server's setup as a
:class:`ServerOptions` and the way to start it as a ``via`` value. Each ``via``
is a small frozen type with its own options:

- :class:`Stdio`\\ ``()``, the default: a new interpreter on a pipe pair. It costs
  an interpreter start and an import of the server, about 0.2 s, and
  needs nothing up front.
- :class:`Multiprocessing`\\ ``()``: a fork of a forkserver that has imported the
  server already, about 26 ms after the first (nixidae/nixidae#551).
  It is the faster choice for a program that starts workers again
  and again, and it is not free: the forkserver starts with the first
  worker, so that worker pays the full start, and a forkserver
  started from a process that has threads already is a hazard
  :mod:`multiprocessing` warns about. Call :func:`start_forkserver` early, before
  the program starts threads.
- :class:`UnixSocket`\\ ``()``: a server on a socket in a private directory. The
  only one a client can reconnect to.
- :class:`huggorm.ssh.Ssh`\\ ``(host)``: the server on another host, over SSH.

A ``via`` is anything with a :meth:`launch`\\ ``(options)`` method that gives an async
context manager of a :class:`transport.Dialer`, so a caller can bring its
own. The functions in :mod:`huggorm.spawn` and :mod:`huggorm.ssh` are the layer
below, for a caller that manages the process or the connection itself.

:func:`attach`\\ ``(server)`` connects to a server something else started.
"""

from __future__ import annotations

import contextlib
import dataclasses
import multiprocessing.forkserver
import os
import sys
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Literal, Protocol

import anyio

from . import namespace, spawn, transport
from .server_options import ServerOptions
from .session import AsyncRemoteSession


class Via(Protocol):
    def launch(self, options: ServerOptions) -> AbstractAsyncContextManager[transport.Dialer]:
        """Start a server set up as *options* says, yield a dialer for
        it, and stop it when the block ends."""
        ...


@dataclass(frozen=True, slots=True)
class Stdio:
    """A server in a new interpreter, on its stdin and stdout."""

    python: str = sys.executable

    def launch(self, options: ServerOptions) -> AbstractAsyncContextManager[transport.Dialer]:
        return spawn.spawned_stdio(options, python=self.python)


@dataclass(frozen=True, slots=True)
class Multiprocessing:
    """A server in a :mod:`multiprocessing` child, on a socket pair.

    ``spawn`` starts a new interpreter for each child. It is the method
    that works in a process that was itself forked from one with a
    forkserver."""

    method: Literal["forkserver", "spawn"] = "forkserver"

    def launch(self, options: ServerOptions) -> AbstractAsyncContextManager[transport.Dialer]:
        return spawn.spawned_process(options, method=self.method)


@dataclass(frozen=True, slots=True)
class UnixSocket:
    """A server on a Unix socket in a private directory."""

    def launch(self, options: ServerOptions) -> AbstractAsyncContextManager[transport.Dialer]:
        return _on_socket(options)


@contextlib.asynccontextmanager
async def _on_socket(options: ServerOptions) -> AsyncIterator[transport.Dialer]:
    async with spawn.spawned(options) as path:
        yield transport.unix(path)


def start_forkserver() -> None:
    """Start the forkserver that :class:`Multiprocessing`\\ ``()`` forks from, with the
    server imported. Call it early: before the program starts threads,
    and before the first worker, which otherwise pays the start."""
    multiprocessing.forkserver.set_forkserver_preload(spawn.FORKSERVER_PRELOAD)
    multiprocessing.forkserver.ensure_running()


@contextlib.asynccontextmanager
async def worker(
    options: ServerOptions | None = None, *, via: Via | None = None, store_uri: str | None = None
) -> AsyncIterator[AsyncRemoteSession]:
    """Start a server *via* a transport (:class:`Stdio`\\ ``()`` unless given), set up
    as *options* says, and yield a session on it. The server stops with
    the block.

    With an overlay, the session's default store is the overlay store.
    ``overlay=TEMPORARY`` makes the root in this host's temporary
    directory, so a *via* to another host cannot use it. The root goes
    when the server exits, after this block, or at the next worker's
    sweep, whatever ends the work."""
    async with _resolved(options or ServerOptions()) as resolved:
        layout = resolved.overlay_namespace()
        if layout is not None and store_uri is None:
            store_uri = layout.store_uri()
        # The launch block ends only after the server exits, so nothing
        # writes to the layers when `_resolved` removes them.
        async with (
            (via or Stdio()).launch(resolved) as dial,
            AsyncRemoteSession.connect(dial, store_uri=store_uri) as session,
        ):
            yield session


@contextlib.asynccontextmanager
async def _resolved(options: ServerOptions) -> AsyncIterator[ServerOptions]:
    if options.overlay is not namespace.TEMPORARY:
        yield options
        return
    root, fd = await anyio.to_thread.run_sync(namespace.make_temporary_root)
    try:
        yield dataclasses.replace(options, overlay=root, remove_overlay=True)
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(namespace.release, root, fd)


def attach(
    server: str | os.PathLike[str] | transport.Dialer,
    *,
    claim: str | None = None,
    store_uri: str | None = None,
) -> AbstractAsyncContextManager[AsyncRemoteSession]:
    """A session on a server something else started: a Unix socket's
    path, or a dialer from :mod:`huggorm.transport`. *claim* adopts the
    leases a previous session detached under that token."""
    return AsyncRemoteSession.connect(server, claim=claim, store_uri=store_uri)
