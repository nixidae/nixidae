"""
:mod:`huggorm.server` listening on SSH itself, through asyncssh (nixidae/nixidae#738).

No sshd on the server host: the server holds its host key and the
``authorized_keys`` it admits, and each SSH session's stdin and stdout
are one connection, served by the same dispatcher as the server's
Unix socket. So one warm server takes clients from both, and a client
that reconnects over SSH claims the state it detached.

A client reaches it with :func:`huggorm.ssh.connected`\\ ``(host, command="")`` or
any SSH client that runs a session; the command a session asks for is
not read. Needs the ``ssh`` extra.
"""

from __future__ import annotations

import contextlib
import logging
import pathlib
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import anyio.abc
import asyncssh
from asyncssh.constants import DISC_TOO_MANY_CONNECTIONS, OPEN_RESOURCE_SHORTAGE

from .server_options import DEFAULT_CONNECTION_LIMIT, SshListen
from .ssh import SshStream
from .supply import key_principal

logger = logging.getLogger(__name__)

#: A silent client is dropped after 3 x 10 s, so its connection ends and
#: its leases wait for a claim instead of a dead peer.
KEEPALIVE_INTERVAL = 10
KEEPALIVE_COUNT_MAX = 3

#: How long a session's graceful close waits for the peer to answer before
#: the whole connection is aborted (nixidae/security#69).
_SSH_CLOSE_GRACE = 2.0


class _ServerSession(SshStream):
    """The server side of an SSH session, whose close releases the
    session's queued answers so a peer that stops reading does not pin the
    server (nixidae/security#69).

    A plain close only sends EOF, which never wakes a send blocked on a
    drain the peer does not read. So this asks for a graceful channel
    close -- a reading peer flushes its last frame and ends -- and, if the
    peer does not answer the close in time, aborts the whole connection,
    which needs no cooperation from the peer. One SSH connection carries
    one principal's sessions, so aborting it ends only that principal's
    link. The client's own session streams keep the plain close."""

    async def aclose(self) -> None:
        chan = self._writer.channel
        with contextlib.suppress(asyncssh.Error, OSError):
            await super().aclose()
        timed_out = False
        with contextlib.suppress(asyncssh.Error, OSError):
            chan.close()
            with anyio.move_on_after(_SSH_CLOSE_GRACE) as scope:
                await chan.wait_closed()
            timed_out = scope.cancel_called
        if timed_out:
            # The peer never answered the close, so its CLOSE never came and
            # the drain stays blocked. Abort the connection: the transport
            # teardown wakes every channel with no peer cooperation.
            with contextlib.suppress(asyncssh.Error, OSError):
                chan.get_connection().abort()


Serve = Callable[..., Awaitable[None]]


class _Held:
    """What each principal holds open: its SSH connections, and the
    sessions over all of them. Neither passes *limit*
    (nixidae/security#70)."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.links: Counter[str] = Counter()
        self.sessions: Counter[str] = Counter()


class _Process(asyncssh.SSHServerProcess[bytes]):
    """A session that says when its channel is gone, also one that never
    asked for a command."""

    def __init__(self, serve: Callable[[Any], Awaitable[None]], gone: Callable[[], None]) -> None:
        # No SFTP factory, and so no version of it and no SCP.
        super().__init__(serve, None, 3, False)
        self._gone = gone

    def connection_lost(self, exc: Exception | None) -> None:
        self._gone()
        super().connection_lost(exc)


class _Admits(asyncssh.SSHServer):
    """Reads ``authorized_keys`` at each connection, as sshd does: a key
    added to the file is admitted with no restart. A file that is absent
    admits nobody. A ``from=`` option holds; a ``cert-authority`` line
    admits nobody.

    :attr:`principal` names the key the client logged in with, and stays
    ``None`` until the login completes. asyncssh validates a key once for
    the client's query and again with its signature, and a client may
    query several keys first. The signed validation is the last one:
    asyncssh sends the success and calls :meth:`auth_completed` straight
    after it, with no await between (``auth.py``, :class:`_ServerPublicKeyAuth`),
    so the key last validated then is the key that logged in."""

    def __init__(
        self,
        authorized_keys: pathlib.Path,
        held: _Held | None = None,
        serve: Callable[[Any], Awaitable[None]] | None = None,
    ) -> None:
        self._held = held or _Held(DEFAULT_CONNECTION_LIMIT)
        self._serve = serve
        self._sessions = 0
        self._authorized_keys = anyio.Path(authorized_keys)
        self._connection: asyncssh.SSHServerConnection | None = None
        self._keys: asyncssh.SSHAuthorizedKeys | None = None
        self._validated: asyncssh.SSHKey | None = None
        self.principal: str | None = None

    def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
        self._connection = conn

    async def begin_auth(self, username: str) -> bool:
        if await self._authorized_keys.exists():
            self._keys = asyncssh.import_authorized_keys(await self._authorized_keys.read_text())
        return True

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        if self._keys is None or self._connection is None or self.principal is not None:
            return False
        host, *_ = self._connection.get_extra_info("peername", ("",))
        if self._keys.validate(key, host, host) is None:
            return False
        self._validated = key
        return True

    def auth_completed(self) -> None:
        if self._validated is None:
            return
        principal = key_principal(self._validated.public_data)
        if self._held.links[principal] >= self._held.limit:
            logger.warning("refused an SSH connection of %s, which holds %d", principal, self._held.limit)
            if self._connection is not None:
                self._connection.disconnect(DISC_TOO_MANY_CONNECTIONS, f"this key holds {self._held.limit} connections")
            return
        self._held.links[principal] += 1
        self.principal = principal

    def session_requested(self) -> _Process | bool:
        if self.principal is None or self._serve is None:
            logger.warning("refused an SSH session that logged in with no key")
            return False
        if self._held.sessions[self.principal] >= self._held.limit:
            logger.warning("refused an SSH session of %s, which holds %d", self.principal, self._held.limit)
            # Before the channel exists, so a refused session costs nothing.
            raise asyncssh.ChannelOpenError(
                OPEN_RESOURCE_SHORTAGE, f"this key holds {self._held.limit} huggorm connections, its limit"
            )
        self._held.sessions[self.principal] += 1
        self._sessions += 1
        return _Process(self._serve, self._session_gone)

    def _session_gone(self) -> None:
        if self.principal is not None and self._sessions:
            self._sessions -= 1
            self._held.sessions[self.principal] -= 1

    def connection_lost(self, exc: Exception | None) -> None:
        if self.principal is None:
            return
        self._held.links[self.principal] -= 1
        while self._sessions:
            self._session_gone()


def load_host_key(path: pathlib.Path) -> asyncssh.SSHKey:
    """The key at *path*, or a new ed25519 key written there."""
    if path.exists():
        return asyncssh.read_private_key(str(path))
    key = asyncssh.generate_private_key("ssh-ed25519")
    key.write_private_key(str(path))
    path.chmod(0o600)
    logger.info("generated an SSH host key at %s", path)
    return key


async def serve_ssh(
    connection: Serve,
    listen: SshListen,
    *,
    task_status: anyio.abc.TaskStatus[int] = anyio.TASK_STATUS_IGNORED,
) -> None:
    """Serve SSH sessions through *connection* (a dispatcher's) until
    cancelled. Reports the bound port, which ``listen.port`` 0 leaves to
    the kernel.

    asyncssh runs each session on a task of its own. The session hands
    its stream to a task in this function's group and waits for it, so
    every connection belongs to a scope this server owns."""
    host_key = await anyio.to_thread.run_sync(load_host_key, listen.host_key)
    async with anyio.create_task_group() as tg:

        async def session(process: Any) -> None:
            # Any: asyncssh.SSHServerProcess[bytes], typed loosely by asyncssh.
            done = anyio.Event()

            async def run() -> None:
                try:
                    principal = process.channel.get_connection().get_owner().principal
                    await connection(_ServerSession(process.stdin, process.stdout), trusted=True, principal=principal)
                finally:
                    done.set()

            tg.start_soon(run)
            await done.wait()
            # The session's channel may be closed or aborted by now.
            with contextlib.suppress(asyncssh.Error, OSError):
                process.exit(0)

        held = _Held(listen.connection_limit)
        acceptor = await asyncssh.listen(
            listen.host,
            listen.port,
            server_host_keys=[host_key],
            server_factory=lambda: _Admits(listen.authorized_keys, held, session),
            encoding=None,
            keepalive_interval=KEEPALIVE_INTERVAL,
            keepalive_count_max=KEEPALIVE_COUNT_MAX,
        )
        try:
            port = acceptor.get_port()
            logger.info("listening on ssh %s:%s", listen.host, port)
            task_status.started(port)
            await anyio.sleep_forever()
        finally:
            with anyio.CancelScope(shield=True):
                acceptor.close()
                with anyio.move_on_after(5):
                    await acceptor.wait_closed()
                tg.cancel_scope.cancel()
