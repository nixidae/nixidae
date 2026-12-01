"""The client half of the warm-server phase (nixidae/nixidae#738).

Runs on the client guest. The server guest runs `huggorm.server SOCKET
--experimental-callbacks --ssh-listen` as a service; each step reaches
it through OpenSSH Unix socket forwarding (`huggorm.ssh.socket_dialer`),
and prints one JSON document.

    first  mount the tree, evaluate one file, detach, leave
    again  claim the state, mount again, evaluate the rest
    drop   claim the state, mount an accessor that signals before a read
           and then waits, and report how the evaluation ends once the
           host breaks the link
    sweep  time each step of a session over one SSH link: `--via socket`
           forwards to the socket through sshd, `--via listen` opens a
           session on the server's own SSH listener
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import pathlib
import sys
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

import anyio
import asyncssh

from huggorm import remote, show, ssh
from huggorm.session import AsyncSession
from huggorm_bindings import (
    FileType,
    SourceAccessor,
    Stat,
    Store,
    filesystem_accessor,
    input_from_attrs,
    set_setting,
)
from huggorm_generated import AsyncEvalState, AsyncStore

DUMMY = "dummy://?read-only=false"
# The link is dead after INTERVAL * COUNT seconds without an answer.
KEEPALIVE_INTERVAL = 2
KEEPALIVE_COUNT = 3


class Via(StrEnum):
    #: sshd forwards each dial to the server's Unix socket.
    SOCKET = "socket"
    #: The server listens on SSH itself; each dial is a session.
    LISTEN = "listen"


@dataclass(frozen=True, slots=True)
class Target:
    server: str
    socket: str
    key: pathlib.Path
    root: pathlib.Path
    store: str
    via: Via = Via.SOCKET
    listen_port: int = 2222

    def _options(self) -> dict[str, Any]:
        # Any: asyncssh's option names.
        return {
            "username": "root",
            "client_keys": [str(self.key)],
            "known_hosts": None,
            "keepalive_interval": KEEPALIVE_INTERVAL,
            "keepalive_count_max": KEEPALIVE_COUNT,
        }

    def dialer(self) -> Any:
        """A new SSH link per dial, through sshd."""
        # Any: huggorm.transport.Dialer, a callable alias.
        return ssh.socket_dialer(self.server, self.socket, **self._options())

    def link(self) -> AbstractAsyncContextManager[asyncssh.SSHClientConnection]:
        """One SSH link that every dial of `over` shares."""
        port = 22 if self.via is Via.SOCKET else self.listen_port
        return asyncssh.connect(self.server, port=port, **self._options())

    def over(self, link: asyncssh.SSHClientConnection) -> Any:
        # Any: huggorm.transport.Dialer, a callable alias.
        if self.via is Via.SOCKET:
            return ssh.forwarded(link, self.socket)
        return ssh.sessions(link)

    def path(self) -> Any:
        return Store(DUMMY).add_accessor_to_store("source", filesystem_accessor(self.root))


class Logged(SourceAccessor):
    """`filesystem_accessor(root)`, with each file read recorded and
    every hook counted."""

    def __init__(self, root: pathlib.Path) -> None:
        super().__init__(filesystem_accessor(root))
        self.files: list[str] = []
        self.calls = 0

    def maybe_lstat(self, path: str) -> Stat | None:
        self.calls += 1
        return super().maybe_lstat(path)

    def read_directory(self, path: str) -> dict[str, FileType | None]:
        self.calls += 1
        return super().read_directory(path)

    def read_link(self, path: str) -> str:
        self.calls += 1
        return super().read_link(path)

    def read_file(self, path: str) -> bytes:
        self.calls += 1
        self.files.append(path)
        return super().read_file(path)


class Stalls:
    """An async accessor whose `read_file` of `stall` writes `marker`
    and then waits forever: the host breaks the link meanwhile."""

    def __init__(self, root: pathlib.Path, stall: str, marker: pathlib.Path) -> None:
        self.below = filesystem_accessor(root)
        self.stall = stall
        self.marker = marker

    async def maybe_lstat(self, path: str) -> Stat | None:
        return self.below.maybe_lstat(path)

    async def read_directory(self, path: str) -> dict[str, FileType | None]:
        return self.below.read_directory(path)

    async def read_link(self, path: str) -> str:
        return self.below.read_link(path)

    async def read_file(self, path: str) -> bytes:
        if path == self.stall:
            await anyio.Path(self.marker).write_text("reading\n")
            # The host breaks the link now; nothing answers this read.
            await anyio.sleep_forever()
        return self.below.read_file(path)


@dataclass(slots=True)
class Report:
    token: str | None = None
    state: str = ""
    mounted_at: str = ""
    value: Any = None  # Any: the project's own JSON, passed through.
    files: list[str] = field(default_factory=list)
    error_type: str = ""
    error: str = ""
    seconds: float = 0.0


async def first(target: Target) -> Report:
    report = Report()
    tree = Logged(target.root)
    async with remote.connect(target.dialer(), experimental_callbacks=True) as client:
        store = await client.acquire(AsyncStore, target.store)
        state = await client.acquire(AsyncEvalState, store)
        mounted = await state.mount(tree, "source", target.path())
        report.mounted_at = await store.print_store_path(await mounted.path())
        report.value = await (await state.eval_file(f"{report.mounted_at}/sub/x.nix")).integer()
        if not await client.detach(all=True):
            raise RuntimeError("detach moved no lease")
        report.token, report.state = client.token, remote.handle_of(state)
    report.files = tree.files
    return report


async def again(target: Target, token: str, state_id: str) -> Report:
    report = Report(token=token, state=state_id)
    tree = Logged(target.root)
    async with remote.connect(target.dialer(), claim=token, experimental_callbacks=True) as client:
        store = await client.acquire(AsyncStore, target.store)
        state = client.proxy(AsyncEvalState, state_id)
        mounted = await state.mount(tree, "source", target.path())
        report.mounted_at = await store.print_store_path(await mounted.path())
        value = await state.eval_file(f"{report.mounted_at}/default.nix")
        report.value = json.loads(await value.to_json())
        await client.detach(all=True)
    report.files = tree.files
    return report


async def drop(target: Target, token: str, state_id: str, marker: pathlib.Path) -> Report:
    report = Report(token=token, state=state_id)
    started = time.monotonic()
    try:
        async with remote.connect(target.dialer(), claim=token, experimental_callbacks=True) as client:
            store = await client.acquire(AsyncStore, target.store)
            state = client.proxy(AsyncEvalState, state_id)
            # A file no earlier step read: the mount keeps every answer,
            # so only an unread file reaches the client.
            mounted = await state.mount(Stalls(target.root, "/unread.txt", marker), "source", target.path())
            root = await store.print_store_path(await mounted.path())
            started = time.monotonic()
            await state.eval_expr(f"builtins.readFile {root}/unread.txt")
    except Exception as error:  # noqa: BLE001 -- how it ends is the result
        report.error_type = type(error).__name__
        report.error = str(error)
    report.seconds = time.monotonic() - started
    return report


@dataclass(slots=True)
class Timed:
    seconds: float
    callbacks: int


@dataclass(slots=True)
class Sweep:
    steps: dict[str, Timed] = field(default_factory=dict)


# Each pass parses anew, so the reads in it run again: what code that
# re-applies a function over the tree does on a warm state.
RERUN = "[ (builtins.readDir ./sub) (builtins.readFile ./hello.txt) (builtins.pathExists ./absent) {n} ]"


async def sweep(target: Target) -> Sweep:
    """One SSH link and a warm connection over it, each operation timed
    with the callbacks it made."""
    report = Sweep()
    tree = Logged(target.root)

    def took(name: str, started: float, before: int) -> None:
        report.steps[name] = Timed(time.monotonic() - started, tree.calls - before)

    # Nix's `path:` scheme sits behind `flakes` (`path.cc:185` of 2.35);
    # Determinate turns it on by default, upstream does not.
    set_setting("extra-experimental-features", "flakes")
    async with AsyncSession(DUMMY) as local:
        here = local.eval(local.store())
        started = time.monotonic()
        async with target.link() as link:
            took("ssh", started, 0)
            dial = target.over(link)
            token, state_id = await session(target, dial, tree, took, here)
            # A new connection over the same link claims the state: what a
            # client pays to reconnect when its SSH link stays up.
            started = time.monotonic()
            async with remote.connect(dial, claim=token, experimental_callbacks=True) as client:
                claimed = client.proxy(AsyncEvalState, state_id)
                await (await claimed.eval_expr("1 + 1")).integer()
            took("reclaim", started, tree.calls)
    return report


async def session(
    target: Target, dial: Any, tree: Logged, took: Callable[[str, float, int], None], here: AsyncEvalState
) -> tuple[str, str]:
    """Each step of one connection; the token and state it detaches."""
    # Any: huggorm.transport.Dialer, a callable alias.
    path = target.path()
    started = time.monotonic()
    async with remote.connect(dial, experimental_callbacks=True) as client:
        took("connect", started, 0)
        started = time.monotonic()
        store = await client.acquire(AsyncStore, target.store)
        state = await client.acquire(AsyncEvalState, store)
        took("acquire", started, 0)
        started = time.monotonic()
        root = await store.print_store_path(await (await state.mount(tree, "source", path)).path())
        took("mount", started, 0)
        for name, expr in (
            ("cold", "builtins.toJSON (import ./default.nix)"),
            ("warm", "builtins.toJSON (import ./default.nix)"),
            ("rerun-1", RERUN.format(n=1)),
            ("rerun-2", RERUN.format(n=2)),
        ):
            before, started = tree.calls, time.monotonic()
            await (await state.eval_expr(expr, root)).to_json()
            took(name, started, before)
        # A second state, shown the tree's shape: only file contents
        # cross the link.
        shaped = await client.acquire(AsyncEvalState, store)
        before, started = tree.calls, time.monotonic()
        shown = await show.show(shaped, await described(here, target.root, tree))
        took("mount+shape", started, before)
        shown_root = await store.print_store_path(shown.path)
        before, started = tree.calls, time.monotonic()
        await (await shaped.eval_expr("builtins.toJSON (import ./default.nix)", shown_root)).to_json()
        took("cold+shape", started, before)
        # An edit: a new store path, so a new mount, shown its new shape.
        # Only the edited file should cross the link.
        await anyio.Path(target.root / "live.txt").write_text(f"edit {time.time_ns()}\n")
        edited = await described(here, target.root, tree)
        before, started = tree.calls, time.monotonic()
        edited_root = await store.print_store_path((await show.show(shaped, edited)).path)
        await (await shaped.eval_expr("builtins.toJSON (import ./default.nix)", edited_root)).to_json()
        took("edit", started, before)
        if not await client.detach(all=True):
            raise RuntimeError("detach moved no lease")
        if client.token is None:
            raise RuntimeError("a detached client has no token")
        return client.token, remote.handle_of(shaped)


async def described(here: AsyncEvalState, root: pathlib.Path, tree: Logged) -> show.Tree:
    """The directory at `root`, described in this process, and read
    through `tree` once mounted."""
    fetched = await show.fetched(here, input_from_attrs({"type": "path", "path": str(root)}))
    return dataclasses.replace(fetched, accessor=tree)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["first", "again", "drop", "sweep"])
    parser.add_argument("--server", required=True)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--key", type=pathlib.Path, required=True)
    parser.add_argument("--root", type=pathlib.Path, required=True)
    parser.add_argument("--store", default=DUMMY)
    parser.add_argument("--token")
    parser.add_argument("--state")
    parser.add_argument("--marker", type=pathlib.Path)
    parser.add_argument("--via", type=Via, choices=list(Via), default=Via.SOCKET)
    parser.add_argument("--listen-port", type=int, default=2222)
    args = parser.parse_args()
    target = Target(args.server, args.socket, args.key, args.root, args.store, args.via, args.listen_port)
    report: Report | Sweep
    match args.step:
        case "sweep":
            report = anyio.run(sweep, target)
        case "first":
            report = anyio.run(first, target)
        case "again":
            report = anyio.run(again, target, args.token, args.state)
        case _:
            report = anyio.run(drop, target, args.token, args.state, args.marker)
    json.dump(asdict(report), sys.stdout)


if __name__ == "__main__":
    main()
