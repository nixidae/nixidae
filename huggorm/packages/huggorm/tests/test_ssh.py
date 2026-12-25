"""A server over an SSH session (nixidae/nixidae#551).

An asyncssh server in this process, with a generated host key, serves
`serve_stream` on each session, so both ends of `SshStream` run over
real SSH and the test stays hermetic.
"""

import contextlib
import functools
import json
import os
import pathlib
import shlex
import socket
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import anyio
import asyncssh
import pytest
from conftest import Server
from test_remote_eval import DUMMY, Counted, local_path
from test_source_accessor import SOURCE, Memory

from huggorm import ServerOptions, remote, transport, worker
from huggorm.server import serve, serve_stream
from huggorm.server_options import DEFAULT_CONNECTION_LIMIT, SshListen
from huggorm.session import AsyncRemoteSession, AsyncSession
from huggorm.ship import NotShippable, server_closure, store_path_of
from huggorm.spawn import STOP_GRACE
from huggorm.ssh import (
    ABSENT,
    PRESENT,
    Ssh,
    SshConnection,
    SshStream,
    connected,
    forwarded,
    guarded_command,
    provisioned,
    sessions,
    socket_dialer,
    spawned,
)
from huggorm.ssh_server import _Admits, _ServerSession
from huggorm.supply import Supplies, key_principal, own_principal
from huggorm_generated import AsyncEvalState, AsyncStore


class _AnyPassword(asyncssh.SSHServer):
    def password_auth_supported(self) -> bool:
        return True

    def validate_password(self, username: str, password: str) -> bool:
        return True


def _guard_answer(command: str) -> bytes | None:
    """What the guard of a `guarded_command` writes on this fake host,
    which holds every interpreter but those under /absent; None for a
    command with no guard."""
    words = shlex.split(command)
    if words[:2] != ["sh", "-c"]:
        return None
    return ABSENT if "/absent/" in words[2] else PRESENT


@pytest.fixture
def ssh_commands() -> list[str]:
    """The command each session asked for, in order."""
    return []


@pytest.fixture
async def ssh_port(ssh_commands: list[str]) -> AsyncIterator[int]:
    """An SSH server on a free local port that serves huggorm on each
    session, whatever command the session asks for."""

    async def session(stdin: Any, stdout: Any, _stderr: Any) -> None:
        command = stdin.channel.get_command()
        ssh_commands.append(command)
        answer = _guard_answer(command)
        if answer is not None:
            stdout.write(answer)
            if answer == ABSENT:
                stdout.channel.exit(0)
                return
        await serve_stream(SshStream(stdin, stdout))
        # What a remote server process does when it exits.
        stdout.channel.exit(0)

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    acceptor = await asyncssh.listen(
        sock=listener,
        server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
        server_factory=_AnyPassword,
        session_factory=session,
        encoding=None,
        line_editor=False,
    )
    try:
        yield listener.getsockname()[1]
    finally:
        acceptor.close()
        await acceptor.wait_closed()


@pytest.fixture
async def ssh_connection(ssh_port: int) -> AsyncIterator[asyncssh.SSHClientConnection]:
    async with asyncssh.connect(
        "127.0.0.1", ssh_port, username="test", password="test", known_hosts=None
    ) as connection:
        yield connection


async def test_a_server_over_ssh_evaluates_and_ends_with_its_session(
    ssh_connection: asyncssh.SSHClientConnection,
) -> None:
    """The stop is shielded, so the time is the measure: a server that
    did not end at EOF holds the block open for `STOP_GRACE`."""
    started = anyio.current_time()
    async with (
        spawned(ssh_connection, "huggorm") as dial,
        AsyncRemoteSession.connect(dial, store_uri="dummy://") as session,
    ):
        state = await session.eval(await session.store())
        value = await state.eval_expr("1 + 1")
        assert await value.integer() == 2
    assert anyio.current_time() - started < STOP_GRACE


async def test_connected_opens_the_connection_itself(ssh_port: int) -> None:
    async with (
        connected(
            "127.0.0.1",
            port=ssh_port,
            username="test",
            password="test",
            command="huggorm",
            known_hosts=None,
        ) as dial,
        AsyncRemoteSession.connect(dial, store_uri="dummy://") as session,
    ):
        state = await session.eval(await session.store())
        value = await state.eval_expr("1 + 1")
        assert await value.integer() == 2


_OPTIONS = ServerOptions(settings={"system": "x86_64-test"}, load_config=True)


async def test_ssh_runs_the_server_command_for_its_options(ssh_port: int, ssh_commands: list[str]) -> None:
    via = Ssh(
        "127.0.0.1",
        port=ssh_port,
        username="test",
        password="test",
        python="/remote/python",
        connect_options={"known_hosts": None},
    )
    async with worker(_OPTIONS, via=via, store_uri="dummy://") as session:
        state = await session.eval(await session.store())
        assert await (await state.eval_expr("1 + 1")).integer() == 2
    assert ssh_commands == [guarded_command(_OPTIONS, python="/remote/python")]


async def test_an_ssh_connection_the_caller_holds_carries_a_worker(
    ssh_connection: asyncssh.SSHClientConnection, ssh_commands: list[str]
) -> None:
    via = SshConnection(ssh_connection)
    async with worker(_OPTIONS, via=via, store_uri="dummy://") as session:
        state = await session.eval(await session.store())
        assert await (await state.eval_expr("1 + 1")).integer() == 2
    assert ssh_commands == [guarded_command(_OPTIONS)]
    assert not ssh_connection.is_closed()


@pytest.mark.parametrize(("python", "answer"), [(sys.executable, PRESENT), ("/absent/python", ABSENT)])
async def test_the_guard_answers_one_byte_from_a_real_shell(python: str, answer: bytes) -> None:
    """The command as a remote shell runs it: `PRESENT` and then the
    server, which ends at EOF; or `ABSENT` and an exit."""
    async with await anyio.open_process(guarded_command(python=python), stderr=None) as process:
        assert process.stdout is not None
        assert process.stdin is not None
        assert await process.stdout.receive(1) == answer
        await process.stdin.aclose()
        with anyio.fail_after(STOP_GRACE):
            assert await process.wait() == 0


async def test_an_interpreter_outside_the_store_is_not_shipped(
    ssh_connection: asyncssh.SSHClientConnection, ssh_commands: list[str]
) -> None:
    """The guard answers ABSENT, and no copy can carry a path outside
    the store, so the start fails before any copy and starts nothing
    more."""
    with pytest.raises(NotShippable, match="outside /nix/store"):
        async with provisioned(ssh_connection, python="/absent/python", source="dummy://"):
            pytest.fail("a server started from an interpreter the host lacks")
    assert ssh_commands == [guarded_command(python="/absent/python")]


@pytest.mark.parametrize(
    ("path", "held"),
    [
        ("/nix/store/abc-venv/bin/python", "/nix/store/abc-venv"),
        ("/nix/store/abc-venv", "/nix/store/abc-venv"),
        ("/nix/store/", None),
        ("/nix/storex/abc/bin", None),
        ("/home/user/python", None),
    ],
)
def test_store_path_of(path: str, held: str | None) -> None:
    assert store_path_of(path, "/nix/store") == held


async def test_a_file_outside_the_closure_is_not_shipped(tmp_path: pathlib.Path) -> None:
    """A module the interpreter's closure lacks, as PYTHONPATH loads
    one: a copy would start a server that cannot import it."""
    outside = tmp_path / "huggorm.py"
    outside.write_text("")
    (tmp_path / "venv" / "bin").mkdir(parents=True)
    (tmp_path / "venv" / "bin" / "python").write_text("")
    async with AsyncSession(DUMMY) as session:
        store = session.store()
        venv = await store.add_path_to_store("venv", str(tmp_path / "venv"))
        python = f"{await store.print_store_path(venv)}/bin/python"
        with pytest.raises(NotShippable, match="outside the closure"):
            await server_closure(store, python, [str(outside)])


# -- a server that already runs, reached over Unix socket forwarding ------


class _Forwarding(_AnyPassword):
    """Forwards a channel to `allowed` only, as an sshd that allows one
    socket would."""

    def __init__(self, allowed: str) -> None:
        self.allowed = allowed

    def unix_connection_requested(self, dest_path: str) -> bool:
        return dest_path == self.allowed

    # Any key: the OpenSSH client runs in batch mode and offers no password.
    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        return True


@pytest.fixture
async def forwarding_port(callback_server: Server) -> AsyncIterator[int]:
    """An SSH server on a free local port that forwards channels to the
    callback server's socket."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    acceptor = await asyncssh.listen(
        sock=listener,
        server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
        server_factory=lambda: _Forwarding(str(callback_server.path)),
        encoding=None,
    )
    try:
        yield listener.getsockname()[1]
    finally:
        acceptor.close()
        await acceptor.wait_closed()


def _dialer(callback_server: Server, port: int) -> Any:
    return socket_dialer(
        "127.0.0.1", str(callback_server.path), port=port, username="t", password="t", known_hosts=None
    )


async def test_a_running_server_serves_two_connections_over_one_ssh_link(
    callback_server: Server, forwarding_port: int
) -> None:
    """The second huggorm connection claims the state the first one
    detached: the server stays warm between them."""
    async with asyncssh.connect(
        "127.0.0.1", forwarding_port, username="t", password="t", known_hosts=None
    ) as connection:
        dial = forwarded(connection, str(callback_server.path))
        async with remote.connect(dial) as first:
            state = await first.acquire(AsyncEvalState, await first.acquire(AsyncStore, DUMMY))
            await state.eval_expr("let x = 40 + 2; in x")
            assert await first.detach(all=True)
            token, state_id = first.token, remote.handle_of(state)
        async with remote.connect(dial, claim=token) as second:
            claimed = second.proxy(AsyncEvalState, state_id)
            assert await (await claimed.eval_expr("1 + 1")).integer() == 2


async def test_a_client_claims_its_state_over_a_new_ssh_link(callback_server: Server, forwarding_port: int) -> None:
    """The first link drops after the client detached. The next dial
    opens a new SSH connection; the client claims its state, mounts its
    tree again, and the server reads the files the first accessor never
    served through the new one."""
    dial = _dialer(callback_server, forwarding_port)
    path = local_path(SOURCE)
    async with remote.connect(dial, experimental_callbacks=True) as first:
        store = await first.acquire(AsyncStore, DUMMY)
        state = await first.acquire(AsyncEvalState, store)
        root = await store.print_store_path(await (await state.mount(Memory(SOURCE), "source", path)).path())
        with anyio.fail_after(30):
            assert await (await state.eval_file(f"{root}/sub/x.nix")).integer() == 42
        assert await first.detach(all=True)
        token, state_id = first.token, remote.handle_of(state)
    fresh = Counted(SOURCE)
    async with remote.connect(dial, claim=token, experimental_callbacks=True) as second:
        claimed = second.proxy(AsyncEvalState, state_id)
        with anyio.fail_after(30):
            await claimed.mount(fresh, "source", path)
            assert await (await claimed.eval_expr(f"(import {root}/default.nix).joined")).string_value() == "hello\n"
    assert "/default.nix" in fresh.reads and "/sub/x.nix" not in fresh.reads


async def test_a_socket_the_ssh_server_refuses_raises_connection_refused(
    callback_server: Server, forwarding_port: int
) -> None:
    dial = socket_dialer(
        "127.0.0.1", "/nowhere.sock", port=forwarding_port, username="t", password="t", known_hosts=None
    )
    with anyio.fail_after(30), pytest.raises(ConnectionRefusedError, match=r"/nowhere\.sock"):
        await dial()


# -- the same server through the OpenSSH client ---------------------------


@pytest.fixture
def ssh_key(tmp_path: pathlib.Path) -> pathlib.Path:
    key = tmp_path / "id_ed25519"
    asyncssh.generate_private_key("ssh-ed25519").write_private_key(str(key))
    key.chmod(0o600)
    return key


def _openssh(path: str, port: int, key: pathlib.Path) -> Any:
    # Any: huggorm.transport.Dialer, a callable alias.
    return transport.openssh(
        "t@127.0.0.1",
        path,
        ssh=os.environ.get("HUGGORM_TEST_SSH", "ssh"),
        options=[
            "-p",
            str(port),
            "-i",
            str(key),
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            "-o",
            "LogLevel=ERROR",
        ],
    )


async def test_openssh_reaches_a_running_server_and_redials(
    callback_server: Server, forwarding_port: int, ssh_key: pathlib.Path
) -> None:
    """One `ssh -W` per dial: the second connection claims the state the
    first detached."""
    dial = _openssh(str(callback_server.path), forwarding_port, ssh_key)
    with anyio.fail_after(60):
        async with remote.connect(dial) as first:
            state = await first.acquire(AsyncEvalState, await first.acquire(AsyncStore, DUMMY))
            assert await (await state.eval_expr("40 + 2")).integer() == 42
            assert await first.detach(all=True)
            token, state_id = first.token, remote.handle_of(state)
        async with remote.connect(dial, claim=token) as second:
            assert await (await second.proxy(AsyncEvalState, state_id).eval_expr("1 + 1")).integer() == 2


async def test_openssh_names_a_socket_the_server_refuses(
    callback_server: Server, forwarding_port: int, ssh_key: pathlib.Path
) -> None:
    dial = _openssh("/nowhere.sock", forwarding_port, ssh_key)
    with anyio.fail_after(60), pytest.raises(transport.SshFailed) as caught:
        async with remote.connect(dial):
            pass
    assert caught.value.returncode == 255
    assert "forwarding failed" in caught.value.stderr or "open failed" in caught.value.stderr


async def test_openssh_names_a_host_that_does_not_answer(ssh_key: pathlib.Path) -> None:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()
    dial = _openssh("/any.sock", port, ssh_key)
    with anyio.fail_after(60), pytest.raises(transport.SshFailed, match="refused"):
        async with remote.connect(dial):
            pass


# -- huggorm.server listening on SSH itself --------------------------------


@dataclass(frozen=True)
class _Listening:
    path: pathlib.Path
    port: int
    key: asyncssh.SSHKey
    authorized: pathlib.Path
    supplies: Supplies


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


@pytest.fixture
def connection_limit() -> int:
    return DEFAULT_CONNECTION_LIMIT


@pytest.fixture
async def listening(tmp_path: pathlib.Path, connection_limit: int) -> AsyncIterator[_Listening]:
    """`serve` on a Unix socket and on SSH, one dispatcher, in this
    process. The client key is the one `authorized_keys` lists."""
    key = asyncssh.generate_private_key("ssh-ed25519")
    authorized = tmp_path / "authorized_keys"
    authorized.write_bytes(key.export_public_key())
    path = tmp_path / "server.sock"
    port = _free_port()
    listen = SshListen("127.0.0.1", port, tmp_path / "host_key", authorized, connection_limit)
    supplies = Supplies(tmp_path / "contents")
    async with anyio.create_task_group() as tg:
        await tg.start(functools.partial(serve, str(path), callbacks=True, ssh=listen, supplies=supplies))
        yield _Listening(path, port, key, authorized, supplies)
        tg.cancel_scope.cancel()


def _over_ssh(at: _Listening, key: asyncssh.SSHKey | None = None) -> Any:
    # Any: an async context manager over a huggorm.transport.Dialer.
    return connected(
        "127.0.0.1",
        port=at.port,
        username="t",
        command="huggorm",
        client_keys=[key or at.key],
        known_hosts=None,
    )


async def test_the_server_listens_on_ssh_itself(listening: _Listening) -> None:
    with anyio.fail_after(60):
        async with _over_ssh(listening) as dial, remote.connect(dial) as client:
            state = await client.acquire(AsyncEvalState, await client.acquire(AsyncStore, DUMMY))
            assert await (await state.eval_expr("40 + 2")).integer() == 42


async def test_the_ssh_listener_refuses_a_key_it_does_not_list(listening: _Listening) -> None:
    stranger = asyncssh.generate_private_key("ssh-ed25519")
    with anyio.fail_after(60), pytest.raises(asyncssh.PermissionDenied):
        async with _over_ssh(listening, stranger):
            pass


async def test_the_ssh_listener_admits_a_key_added_while_it_runs(listening: _Listening) -> None:
    later = asyncssh.generate_private_key("ssh-ed25519")
    with anyio.fail_after(60):
        authorized = anyio.Path(listening.authorized)
        await authorized.write_bytes(await authorized.read_bytes() + later.export_public_key())
        async with _over_ssh(listening, later) as dial, remote.connect(dial) as client:
            state = await client.acquire(AsyncEvalState, await client.acquire(AsyncStore, DUMMY))
            assert await (await state.eval_expr("1")).integer() == 1


async def test_each_key_and_the_servers_own_user_get_a_file_store_of_their_own(listening: _Listening) -> None:
    """nixidae/nixidae#1710: a state is given the store of the principal
    its connection logged in as, never a store another key shares."""
    other = asyncssh.generate_private_key("ssh-ed25519")
    authorized = anyio.Path(listening.authorized)
    await authorized.write_bytes(await authorized.read_bytes() + other.export_public_key())
    with anyio.fail_after(60):
        for key in (listening.key, other):
            async with _over_ssh(listening, key) as dial, remote.connect(dial) as client:
                await client.acquire(AsyncEvalState, await client.acquire(AsyncStore, DUMMY))
        async with remote.connect(listening.path) as local:
            await local.acquire(AsyncEvalState, await local.acquire(AsyncStore, DUMMY))
    assert listening.supplies.principals == {
        key_principal(listening.key.public_data),
        key_principal(other.public_data),
        own_principal(),
    }


class _Peer:
    def get_extra_info(self, name: str, default: Any = None) -> Any:
        return ("127.0.0.1", 22) if name == "peername" else default


async def test_the_principal_is_the_key_that_signed_not_one_only_queried(tmp_path: pathlib.Path) -> None:
    """A client may query key V and then log in with key A. asyncssh
    validates the signing key last, so A is the principal, and no later
    validation changes it."""
    # A login offers public keys: a private key compares unequal to its own public half.
    queried, signed = (asyncssh.generate_private_key("ssh-ed25519").convert_to_public() for _ in range(2))
    authorized = tmp_path / "authorized_keys"
    authorized.write_bytes(queried.export_public_key() + signed.export_public_key())
    admits = _Admits(authorized)
    admits.connection_made(_Peer())  # type: ignore[arg-type]  # a stand-in that answers peername alone
    assert await admits.begin_auth("t")
    assert admits.validate_public_key("t", queried)
    assert admits.validate_public_key("t", signed)
    assert admits.principal is None
    admits.auth_completed()
    assert not admits.validate_public_key("t", queried)
    assert admits.principal == key_principal(signed.public_data)


def _link(at: _Listening, key: asyncssh.SSHKey | None = None) -> Any:
    # Any: asyncssh types connect's result as an untyped context manager.
    return asyncssh.connect("127.0.0.1", at.port, username="t", client_keys=[key or at.key], known_hosts=None)


@pytest.mark.parametrize("connection_limit", [2])
async def test_a_key_opens_no_session_past_its_limit(listening: _Listening) -> None:
    """nixidae/security#70. A session that asks for no command counts too, another key has a limit of its own,
    and a session that ends makes room."""
    other = asyncssh.generate_private_key("ssh-ed25519")
    authorized = anyio.Path(listening.authorized)
    await authorized.write_bytes(await authorized.read_bytes() + other.export_public_key())
    with anyio.fail_after(60):
        async with _link(listening) as one, _link(listening) as two, _link(listening, other) as stranger:
            first = await one.create_process(encoding=None)
            await two.create_process(encoding=None)
            for link in (one, two):
                with pytest.raises(asyncssh.ChannelOpenError, match="its limit"):
                    await link.create_process(encoding=None)
            await stranger.create_process(encoding=None)
            first.close()
            await first.wait_closed()
            await one.create_process(encoding=None)


@pytest.mark.parametrize("connection_limit", [2])
async def test_a_key_opens_no_ssh_connection_past_its_limit(listening: _Listening) -> None:
    with anyio.fail_after(60):
        async with _link(listening), _link(listening) as two:
            async with _link(listening) as three:
                await three.wait_closed()
            two.close()
            await two.wait_closed()
            async with _link(listening) as four:
                await four.create_process(encoding=None)


async def test_the_ssh_listener_admits_nobody_without_authorized_keys(listening: _Listening) -> None:
    await anyio.Path(listening.authorized).unlink()
    with anyio.fail_after(60), pytest.raises(asyncssh.PermissionDenied):
        async with _over_ssh(listening):
            pass


async def test_a_client_claims_its_state_over_a_new_session_on_the_same_link(listening: _Listening) -> None:
    with anyio.fail_after(60):
        async with asyncssh.connect(
            "127.0.0.1", port=listening.port, username="t", client_keys=[listening.key], known_hosts=None
        ) as link:
            dial = sessions(link)
            async with remote.connect(dial) as first:
                state = await first.acquire(AsyncEvalState, await first.acquire(AsyncStore, DUMMY))
                assert await (await state.eval_expr("40 + 2")).integer() == 42
                assert await first.detach(all=True)
                token, state_id = first.token, remote.handle_of(state)
            async with remote.connect(dial, claim=token) as second:
                claimed = second.proxy(AsyncEvalState, state_id)
                assert await (await claimed.eval_expr("1 + 1")).integer() == 2


async def test_a_state_detached_on_the_socket_is_claimed_over_ssh(listening: _Listening) -> None:
    """One dispatcher serves both listeners, so the token is good on
    either."""
    with anyio.fail_after(60):
        async with remote.connect(listening.path, experimental_callbacks=True) as local:
            store = await local.acquire(AsyncStore, DUMMY)
            state = await local.acquire(AsyncEvalState, store)
            mounted = await state.mount(Memory(SOURCE), "source", local_path(SOURCE))
            root = await store.print_store_path(await mounted.path())
            assert await (await state.eval_file(f"{root}/sub/x.nix")).integer() == 42
            assert await local.detach(all=True)
            token, state_id = local.token, remote.handle_of(state)
        fresh = Counted(SOURCE)
        async with (
            _over_ssh(listening) as dial,
            remote.connect(dial, claim=token, experimental_callbacks=True) as far,
        ):
            claimed = far.proxy(AsyncEvalState, state_id)
            await claimed.mount(fresh, "source", local_path(SOURCE))
            got = json.loads(await (await claimed.eval_file(f"{root}/default.nix")).to_json())
    assert got["imported"] == 42
    assert "/sub/x.nix" not in fresh.reads


async def _blocked_send_released(tmp_path: pathlib.Path, stream_cls: type[SshStream]) -> bool:
    """Open one SSH session whose client never reads, block a large send on
    the server side, close that server stream, and report whether the send
    ended within the grace. The peer's tiny receive window and the server's
    64 KiB send high-water make the drain block; only a close that reaches
    the peer (or aborts the link) wakes it (nixidae/security#69)."""
    key = asyncssh.generate_private_key("ssh-ed25519")
    authorized = tmp_path / "authorized_keys"
    authorized.write_bytes(key.export_public_key())
    host_key = tmp_path / "host_key"
    asyncssh.generate_private_key("ssh-ed25519").write_private_key(str(host_key))

    captured: list[Any] = []
    got = anyio.Event()
    keep = anyio.Event()

    async def factory(process: Any) -> None:
        captured.append(process)
        got.set()
        await keep.wait()

    acceptor = await asyncssh.listen(
        "127.0.0.1",
        0,
        server_host_keys=[str(host_key)],
        authorized_client_keys=str(authorized),
        process_factory=factory,
        encoding=None,
    )
    released = anyio.Event()
    conn: Any = None
    try:
        conn = await asyncssh.connect(
            "127.0.0.1", port=acceptor.get_port(), username="t", client_keys=[key], known_hosts=None
        )
        # The client opens the session with a tiny receive window and never
        # reads it, so the server's answers pile up behind a full window.
        await conn.create_process(encoding=None, window=2048)
        with anyio.fail_after(30):
            await got.wait()
        server = captured[0]
        stream = stream_cls(server.stdin, server.stdout)

        async with anyio.create_task_group() as tg:

            async def sender() -> None:
                with contextlib.suppress(anyio.BrokenResourceError, anyio.ClosedResourceError):
                    await stream.send(b"x" * 200_000)
                released.set()

            tg.start_soon(sender)
            await anyio.wait_all_tasks_blocked()
            await stream.aclose()
            with anyio.move_on_after(10):
                await released.wait()
            result = released.is_set()
            if not result:
                conn.close()
            tg.cancel_scope.cancel()
    finally:
        keep.set()
        if conn is not None:
            conn.close()
            with anyio.move_on_after(5):
                await conn.wait_closed()
        acceptor.close()
        with anyio.move_on_after(5):
            await acceptor.wait_closed()
    return result


async def test_a_server_ssh_session_is_let_go_when_its_peer_stops_reading(tmp_path: pathlib.Path) -> None:
    """Closing the server side of an SSH session frees a send blocked on a
    peer that stopped reading (nixidae/security#69). A plain `SshStream`
    close sends EOF, which never wakes the drain; `_ServerSession` closes
    the channel so the peer answers and the send ends."""
    assert await _blocked_send_released(tmp_path, _ServerSession), (
        "the server SSH session pinned a send after its peer stopped reading"
    )
