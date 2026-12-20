"""
A server this process starts, and stops with the block.

:func:`spawned` runs a server on a Unix socket. The server says when it
listens on a pipe (``--ready-fd``), so the caller waits on that rather
than trying the socket until it answers. A server that dies first
closes the pipe, and the caller reads its exit status instead of a
timeout.

:func:`spawned_stdio` runs a server on its own stdin and stdout, for one
connection. WELCOME is the ready signal, and the server exits when the
caller closes its stdin.

:func:`spawned_process` runs a server in a :mod:`multiprocessing` child on one
end of a socket pair. From a forkserver that has imported the server
already, a child starts without importing it again (measured on
nixidae/nixidae#551).
"""

from __future__ import annotations

import contextlib
import ctypes
import multiprocessing
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator
from typing import Any

import anyio
import anyio.abc
from anyio.streams.stapled import StapledByteStream

from . import server, transport
from .server_options import ServerOptions

#: How long a stopped server may take to close its states before it is
#: killed. A call blocked in a system call holds the stop open.
STOP_GRACE = 5.0


#: The server's entry point, formatted with the caller's pid. Not
#: ``-m huggorm.server``: the package imports that module, so runpy warns
#: on every start, into the caller's stderr.
_MAIN = "from huggorm.spawn import die_with_parent; die_with_parent({parent}); from huggorm.server import main; main()"

_PR_SET_PDEATHSIG = 1


def die_with_parent(parent: int) -> None:
    """SIGTERM this process when *parent* dies, as the server's own stop does (nixidae/nixidae#1451).

    A SIGKILLed caller left its socket server running for ever: :func:`serve` ends only on a signal. A parent that
    died before the signal was set is already gone, so the check after it ends this process at once. macOS has
    no ``PR_SET_PDEATHSIG``.
    """
    if sys.platform != "linux":
        return
    ctypes.CDLL(None, use_errno=True).prctl(_PR_SET_PDEATHSIG, signal.SIGTERM, 0, 0, 0)
    if os.getppid() != parent:
        os.kill(os.getpid(), signal.SIGTERM)


#: What a forkserver imports once, so that its children start warm.
FORKSERVER_PRELOAD = ["huggorm.server"]


class ServerExited(RuntimeError):
    """The server exited before it listened. Its own stderr says why."""


@contextlib.asynccontextmanager
async def spawned(options: ServerOptions | None = None) -> AsyncIterator[str]:
    """Run :mod:`huggorm.server` set up as *options* says, on a socket in a
    private directory, and yield the socket's path once it listens.

    The server inherits stderr, so its reason for failing reaches the
    caller's terminal. Leaving the block stops it with SIGTERM."""
    directory = await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(prefix="huggorm-"))
    path = os.path.join(directory, "server.sock")
    read_fd, write_fd = os.pipe()
    try:
        try:
            process = await anyio.open_process(
                [
                    sys.executable,
                    "-c",
                    _MAIN.format(parent=os.getpid()),
                    path,
                    *_argv(options),
                    "--ready-fd",
                    str(write_fd),
                ],
                stdin=subprocess.DEVNULL,
                stdout=None,
                stderr=None,
                pass_fds=(write_fd,),
            )
        finally:
            os.close(write_fd)
        async with process:
            try:
                await anyio.wait_readable(read_fd)
                if not os.read(read_fd, 64):
                    raise ServerExited(f"the server exited with status {await process.wait()} before it listened")
                yield path
            finally:
                with anyio.CancelScope(shield=True):
                    if process.returncode is None:
                        process.terminate()
                        with anyio.move_on_after(STOP_GRACE):
                            await process.wait()
                        if process.returncode is None:
                            process.kill()
                            await process.wait()
    finally:
        os.close(read_fd)
        await anyio.to_thread.run_sync(lambda: shutil.rmtree(directory))


@contextlib.asynccontextmanager
async def spawned_stdio(
    options: ServerOptions | None = None, *, python: str = sys.executable
) -> AsyncIterator[transport.Dialer]:
    """Run ``huggorm.server --stdio`` under *python*, set up as *options*
    says, and yield a dialer for its one connection.

    The server inherits stderr. Leaving the block closes its stdin; the
    server ends its connection at EOF and exits. One that has not exited
    after :data:`STOP_GRACE` seconds is terminated, then killed."""
    process = await anyio.open_process(
        [python, "-c", _MAIN.format(parent=os.getpid()), "--stdio", *_argv(options)], stderr=None
    )
    async with process:
        if process.stdin is None or process.stdout is None:
            raise RuntimeError("open_process gave no stdin or stdout pipe")
        try:
            yield transport.once(StapledByteStream(process.stdin, process.stdout), "a stdio server")
        finally:
            with anyio.CancelScope(shield=True):
                await process.stdin.aclose()
                with anyio.move_on_after(STOP_GRACE):
                    await process.wait()
                if process.returncode is None:
                    process.terminate()
                    with anyio.move_on_after(STOP_GRACE):
                        await process.wait()
                if process.returncode is None:
                    process.kill()
                    await process.wait()


@contextlib.asynccontextmanager
async def spawned_process(
    options: ServerOptions | None = None, *, method: str = "forkserver"
) -> AsyncIterator[transport.Dialer]:
    """Run a server in a :mod:`multiprocessing` child started by *method*,
    set up as *options* says, and yield a dialer for its one connection.

    A forkserver imports :mod:`huggorm.server` once, and each child is a fork
    of it. ``spawn`` imports it in every child; it is the method that works
    from a process that was itself forked from one with a forkserver.

    Leaving the block closes the socket; the child ends its connection
    and exits. One that has not exited after :data:`STOP_GRACE` seconds is
    terminated, then killed."""
    # Any: typeshed gives `BaseContext`, for a method named at run time,
    # no `Process` and no `set_forkserver_preload`.
    context: Any = multiprocessing.get_context(method)
    if method == "forkserver":
        context.set_forkserver_preload(FORKSERVER_PRELOAD)
    ours, theirs = socket.socketpair()
    process = context.Process(target=server.serve_on_socket, args=(theirs, options or ServerOptions()), daemon=True)
    try:
        await anyio.to_thread.run_sync(process.start)
    finally:
        theirs.close()
    stream = await anyio.abc.SocketStream.from_socket(ours)
    try:
        yield transport.once(stream, "a multiprocessing server")
    finally:
        with anyio.CancelScope(shield=True):
            await stream.aclose()
            await anyio.to_thread.run_sync(process.join, STOP_GRACE)
            if process.exitcode is None:
                process.terminate()
                await anyio.to_thread.run_sync(process.join, STOP_GRACE)
            if process.exitcode is None:
                process.kill()
                await anyio.to_thread.run_sync(process.join)


def _argv(options: ServerOptions | None) -> list[str]:
    return (options or ServerOptions()).argv()
