"""Each guest's `Machine`, for a process other than the run's.

A pytest that drives vivarium from outside (nixidae/nixidae#1413) holds
no `Session`: the run is its own process, in its own user namespace, and
the test reaches its guests through `SOCKET`. Each connection is arpyc,
the agent channel's protocol, so a call is one round trip. A test holds a
`RemoteMachine` for each guest:

    out = (await vm.succeed("hostname")).stdout
    ip = await vm.get("uplink_ip")

`RemoteMachine` is the wire API: the socket serves only the methods it
declares (`CALLS`) and the attributes `get` names (`READABLE`). Each
method takes `Machine`'s own signature, so a rename fails the type check
on both sides. Arguments and results are plain data, and a list arrives
as a tuple. A `CommandResult` crosses as a tuple and arrives rebuilt.

The socket is 0600, as the control socket is, and exists only where the
control socket does: never in a sandboxed check.
"""

from __future__ import annotations

import dataclasses
import functools
import inspect
import operator
import os
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import TYPE_CHECKING, Any, Concatenate, Final, Literal, get_args

import anyio
from anyio.abc import SocketAttribute
from vivarium_agent.arpyc import AsyncConnection, Service, listen
from vivarium_runner import Battery, Files, Memory, Motion, Mouse, Net, Proc, Screen, Touch, Units
from vivarium_runner.control import CommandResult
from vivarium_runner.machine import Machine, MachineError

from . import places
from .control import reachable
from .pool import Pool

if TYPE_CHECKING:
    from anyio.abc import SocketStream, TaskStatus

    from .session import Session

SOCKET: Final = "machines.sock"

type Readable = Literal[
    "name", "ip", "uplink_ip", "control_kind", "memory.can_resize", "screen.size", "can_resize", "screen_size"
]
"""The attributes and properties `RemoteMachine.get` reads, a group's as ``screen.size``."""

READABLE: Final = frozenset(get_args(Readable.__value__))


_calls: set[str] = set()


def _remote[G, **P, R](
    method: Callable[Concatenate[G, P], Awaitable[R]], group: str = ""
) -> Callable[Concatenate[_Remote, P], Coroutine[Any, Any, R]]:
    """`method` of the guest's `Machine`, or of its *group*, as one round trip."""
    name = _listed(method, group)

    @functools.wraps(method)
    async def call(self: _Remote, *args: P.args, **kwargs: P.kwargs) -> R:
        result: R = await self.conn.call("call", (self.name, name, args, kwargs), {})
        return result

    return call


def _remote_plain[G, **P, R](
    method: Callable[Concatenate[G, P], R], group: str = ""
) -> Callable[Concatenate[_Remote, P], Coroutine[Any, Any, R]]:
    """`_remote` for a method that is not a coroutine on the run's side."""
    name = _listed(method, group)

    @functools.wraps(method)
    async def call(self: _Remote, *args: P.args, **kwargs: P.kwargs) -> R:
        result: R = await self.conn.call("call", (self.name, name, args, kwargs), {})
        return result

    return call


def _remote_result[**P](
    method: Callable[Concatenate[Machine, P], Awaitable[CommandResult]],
) -> Callable[Concatenate[RemoteMachine, P], Coroutine[Any, Any, CommandResult]]:
    """`_remote` for a method that returns a `CommandResult`."""
    name = _listed(method)

    @functools.wraps(method)
    async def call(self: RemoteMachine, *args: P.args, **kwargs: P.kwargs) -> CommandResult:
        returncode, stdout, stderr = await self.conn.call("call", (self.name, name, args, kwargs), {})
        return CommandResult(returncode, stdout, stderr)

    return call


def _listed(method: Callable[..., object], group: str = "") -> str:
    name = f"{group}.{method.__name__}" if group else method.__name__
    _calls.add(name)
    return name


class _Remote:
    """What a call needs: the connection, and which guest it is for."""

    def __init__(self, conn: AsyncConnection, name: str) -> None:
        self.conn = conn
        self.name = name


class RemoteUnits(_Remote):
    """`vm.units` of a guest of another process's run."""

    state = _remote(Units.state, "units")
    info = _remote(Units.info, "units")
    find = _remote(Units.find, "units")
    failed = _remote(Units.failed, "units")
    wait_no_jobs = _remote(Units.wait_no_jobs, "units")
    main_pid = _remote(Units.main_pid, "units")
    start = _remote(Units.start, "units")
    stop = _remote(Units.stop, "units")
    restart = _remote(Units.restart, "units")
    reload = _remote(Units.reload, "units")
    run = _remote(Units.run, "units")
    kill = _remote(Units.kill, "units")
    daemon_reload = _remote(Units.daemon_reload, "units")
    wait = _remote(Units.wait, "units")
    wait_ended = _remote(Units.wait_ended, "units")
    journal = _remote(Units.journal, "units")
    messages = _remote(Units.messages, "units")
    wait_message = _remote(Units.wait_message, "units")


class RemoteFiles(_Remote):
    """`vm.files` of a guest of another process's run."""

    exists = _remote(Files.exists, "files")
    stat = _remote(Files.stat, "files")
    wait = _remote(Files.wait, "files")
    read_bytes = _remote(Files.read_bytes, "files")
    read_text = _remote(Files.read_text, "files")
    write_bytes = _remote(Files.write_bytes, "files")
    write_text = _remote(Files.write_text, "files")
    write_kernel = _remote(Files.write_kernel, "files")
    append_text = _remote(Files.append_text, "files")
    read_link = _remote(Files.read_link, "files")
    resolve = _remote(Files.resolve, "files")
    names = _remote(Files.names, "files")
    make_directory = _remote(Files.make_directory, "files")
    remove = _remote(Files.remove, "files")
    rename = _remote(Files.rename, "files")
    copy = _remote(Files.copy, "files")
    link = _remote(Files.link, "files")
    set_mode = _remote(Files.set_mode, "files")
    set_owner = _remote(Files.set_owner, "files")
    find = _remote(Files.find, "files")
    mounts = _remote(Files.mounts, "files")
    mount = _remote(Files.mount, "files")


class RemoteNet(_Remote):
    """`vm.net` of a guest of another process's run."""

    devices = _remote(Net.devices, "net")
    device = _remote(Net.device, "net")
    addresses = _remote(Net.addresses, "net")
    wait_address = _remote(Net.wait_address, "net")
    routes = _remote(Net.routes, "net")
    route_to = _remote(Net.route_to, "net")
    set_route = _remote(Net.set_route, "net")
    remove_route = _remote(Net.remove_route, "net")
    listening = _remote(Net.listening, "net")
    wait_listening = _remote(Net.wait_listening, "net")
    connections = _remote(Net.connections, "net")
    unix_sockets = _remote(Net.unix_sockets, "net")
    lookup = _remote(Net.lookup, "net")
    ping = _remote(Net.ping, "net")
    answers = _remote(Net.answers, "net")
    wait_answers = _remote(Net.wait_answers, "net")
    wait_silent = _remote(Net.wait_silent, "net")
    http = _remote(Net.http, "net")
    wait_http = _remote(Net.wait_http, "net")
    exchange = _remote(Net.exchange, "net")


class RemoteProc(_Remote):
    """`vm.proc` of a guest of another process's run."""

    find = _remote(Proc.find, "proc")
    count = _remote(Proc.count, "proc")
    alive = _remote(Proc.alive, "proc")
    wait_gone = _remote(Proc.wait_gone, "proc")
    signal = _remote(Proc.signal, "proc")
    environment = _remote(Proc.environment, "proc")
    program = _remote(Proc.program, "proc")
    cpus = _remote(Proc.cpus, "proc")
    pressure = _remote(Proc.pressure, "proc")


class RemoteMemory(_Remote):
    """`vm.memory` of a guest of another process's run. `can_resize` is read with ``vm.get("memory.can_resize")``."""

    info = _remote(Memory.info, "memory")
    counters = _remote(Memory.counters, "memory")
    host_kib = _remote_plain(Memory.host_kib, "memory")
    drop_caches = _remote(Memory.drop_caches, "memory")
    shrink = _remote(Memory.shrink, "memory")
    grow = _remote(Memory.grow, "memory")


class RemoteScreen(_Remote):
    """`vm.screen` of a guest of another process's run, without what returns a path or OCR's boxes.

    `size` is read with ``vm.get("screen.size")``.
    """

    text = _remote(Screen.text, "screen")
    turn = _remote_plain(Screen.turn, "screen")
    at = _remote_plain(Screen.at, "screen")
    send_key = _remote(Screen.send_key, "screen")
    send_chars = _remote(Screen.send_chars, "screen")
    move = _remote(Screen.move, "screen")
    press = _remote(Screen.press, "screen")
    release = _remote(Screen.release, "screen")
    click = _remote(Screen.click, "screen")
    drag = _remote(Screen.drag, "screen")
    scroll = _remote(Screen.scroll, "screen")


class RemoteTouch(_Remote):
    """`vm.touch` of a guest of another process's run, without free fingers and OCR's boxes."""

    tap = _remote(Touch.tap, "touch")
    long_press = _remote(Touch.long_press, "touch")
    swipe = _remote(Touch.swipe, "touch")
    pinch = _remote(Touch.pinch, "touch")


class RemoteMouse(_Remote):
    """`vm.mouse` of a guest of another process's run."""

    move = _remote(Mouse.move, "mouse")
    press = _remote(Mouse.press, "mouse")
    release = _remote(Mouse.release, "mouse")
    click = _remote(Mouse.click, "mouse")
    scroll = _remote(Mouse.scroll, "mouse")


class RemoteMotion(_Remote):
    """`vm.motion` of a guest of another process's run."""

    turn = _remote(Motion.turn, "motion")
    accelerate = _remote(Motion.accelerate, "motion")
    near = _remote(Motion.near, "motion")
    away = _remote(Motion.away, "motion")


class RemoteBattery(_Remote):
    """`vm.battery` of a guest of another process's run."""

    level = _remote(Battery.level, "battery")
    plug = _remote(Battery.plug, "battery")
    unplug = _remote(Battery.unplug, "battery")


class RemoteMachine(_Remote):
    """A guest of another process's run. The test side of `machines.sock`."""

    @property
    def units(self) -> RemoteUnits:
        """The guest's systemd units and their journal."""
        return RemoteUnits(self.conn, self.name)

    @property
    def files(self) -> RemoteFiles:
        """The guest's files, directories and mounts."""
        return RemoteFiles(self.conn, self.name)

    @property
    def net(self) -> RemoteNet:
        """The guest's own view of its network."""
        return RemoteNet(self.conn, self.name)

    @property
    def proc(self) -> RemoteProc:
        """The guest's processes."""
        return RemoteProc(self.conn, self.name)

    @property
    def memory(self) -> RemoteMemory:
        """The guest's memory, and what it costs the host."""
        return RemoteMemory(self.conn, self.name)

    @property
    def screen(self) -> RemoteScreen:
        """The guest's screen, keyboard and pointer."""
        return RemoteScreen(self.conn, self.name)

    @property
    def touch(self) -> RemoteTouch:
        """Fingers on the guest's touchscreen."""
        return RemoteTouch(self.conn, self.name)

    @property
    def mouse(self) -> RemoteMouse:
        """The guest's relative mouse."""
        return RemoteMouse(self.conn, self.name)

    @property
    def motion(self) -> RemoteMotion:
        """How the guest's device is held."""
        return RemoteMotion(self.conn, self.name)

    @property
    def battery(self) -> RemoteBattery:
        """How full the guest's battery is, and what charges it."""
        return RemoteBattery(self.conn, self.name)

    execute = _remote_result(Machine.execute)
    succeed = _remote_result(Machine.succeed)
    fail = _remote_result(Machine.fail)
    switch_to = _remote_result(Machine.switch_to)
    add_closure = _remote(Machine.add_closure)
    add_paths = _remote(Machine.add_paths)
    unit_state = _remote(Machine.unit_state)
    unit_info = _remote(Machine.unit_info)
    listening = _remote(Machine.listening)
    relay = _remote(Machine.relay)
    count_processes = _remote(Machine.count_processes)
    exists = _remote(Machine.exists)
    read_bytes = _remote(Machine.read_bytes)
    read_text = _remote(Machine.read_text)
    write_bytes = _remote(Machine.write_bytes)
    write_text = _remote(Machine.write_text)
    journal = _remote(Machine.journal)
    meminfo = _remote(Machine.meminfo)
    host_memory_kib = _remote_plain(Machine.host_memory_kib)
    drop_caches = _remote(Machine.drop_caches)
    shrink = _remote(Machine.shrink)
    grow = _remote(Machine.grow)
    console_tail = _remote_plain(Machine.console_tail)
    wait_for_console_text = _remote(Machine.wait_for_console_text)
    wait_for_unit = _remote(Machine.wait_for_unit)
    wait_for_port = _remote(Machine.wait_for_port)
    wait_until_succeeds = _remote_result(Machine.wait_until_succeeds)
    wait_until_fails = _remote_result(Machine.wait_until_fails)
    screen_text = _remote(Machine.screen_text)
    send_key = _remote(Machine.send_key)
    send_chars = _remote(Machine.send_chars)
    move = _remote(Machine.move)
    press = _remote(Machine.press)
    release = _remote(Machine.release)
    click = _remote(Machine.click)
    drag = _remote(Machine.drag)
    scroll = _remote(Machine.scroll)

    async def get(self, attribute: Readable) -> Any:  # noqa: ANN401 -- the attribute's own type
        """A plain attribute or property, such as `uplink_ip`."""
        return await self.conn.call("get", (self.name, attribute), {})

    async def artifacts(self) -> str | None:
        """The host directory that is the guest's `/artifacts`."""
        found: str | None = await self.conn.call("artifacts", (self.name,), {})
        return found

    async def until[T](
        self,
        what: str,
        check: Callable[[], Awaitable[T | None]],
        timeout: float = 120,
        poll: float = 1.0,
        evidence: Callable[[], Awaitable[str]] | None = None,
    ) -> T:
        """`Machine.until`, with *check* run in the test: a function does
        not cross the socket."""
        try:
            with anyio.fail_after(timeout):
                while True:
                    value = await check()
                    if value is not None:
                        return value
                    await anyio.sleep(poll)
        except TimeoutError:
            seen = f":\n{await evidence()}" if evidence is not None else ""
            raise MachineError(f"[{self.name}] {what}: not reached within {timeout:.0f}s{seen}") from None

    async def never(
        self,
        what: str,
        check: Callable[[], Awaitable[object | None]],
        timeout: float,
        poll: float = 1.0,
    ) -> None:
        """`Machine.never`, with *check* run in the test."""
        started = time.monotonic()
        with anyio.move_on_after(timeout):
            while True:
                value = await check()
                if value is not None:
                    raise MachineError(
                        f"[{self.name}] {what}: happened after {time.monotonic() - started:.0f}s:\n{value}"
                    )
                await anyio.sleep(poll)

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 -- never returns
        if name in READABLE:
            raise AttributeError(f"{name} is the guest's: read it with `await vm.get({name!r})`")
        if hasattr(Machine, name) and not name.startswith("_"):
            raise AttributeError(f"Machine.{name} does not cross machines.sock; see vivarium.remote.CALLS")
        raise AttributeError(name)

    def __repr__(self) -> str:
        return f"<RemoteMachine {self.name}>"


CALLS: Final = frozenset(_calls)
"""The `Machine` methods `machines.sock` calls, a group's as ``units.state``: those `RemoteMachine` and its groups declare."""


class MachinesService(Service):
    """`machines`, `call`, `get` and `artifacts` on the run's guests that are up,
    and `acquire` and `release` of pool guests (`vivarium.pool`)."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._pool: Pool | None = None

    @property
    def pool(self) -> Pool:
        """One for the run, made at its first request: every client of machines.sock shares it."""
        if self._pool is None:
            self._pool = Pool(self.session.cloud)
        return self._pool

    async def exposed_acquire(self, template: str, clean: bool, spares: int) -> str:  # noqa: FBT001 -- arpyc passes it positionally
        return await self.pool.acquire(template, clean=clean, spares=spares)

    async def exposed_release(self, name: str, dirty: bool) -> None:  # noqa: FBT001 -- arpyc passes it positionally
        await self.pool.release(name, dirty=dirty)

    def exposed_machines(self) -> tuple[str, ...]:
        return tuple(self.session.vms_up)

    def exposed_get(self, machine: str, name: str) -> Any:  # noqa: ANN401 -- one of READABLE
        if name not in READABLE:
            raise AttributeError(
                f"{name} is not readable through machines.sock; these are: {', '.join(sorted(READABLE))}"
            )
        return operator.attrgetter(name)(self.session.vms_up[machine])

    def exposed_artifacts(self, machine: str) -> str | None:
        """A `Path` does not cross the wire, so `get` cannot carry it."""
        path = self.session.vms_up[machine].artifacts
        return None if path is None else str(path)

    async def exposed_call(
        self,
        machine: str,
        method: str,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> Any:  # noqa: ANN401 -- what the method returns
        if method not in CALLS:
            raise AttributeError(f"Machine.{method} is not served by machines.sock")
        result = operator.attrgetter(method)(self.session.vms_up[machine])(*args, **kwargs)
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, CommandResult):
            return dataclasses.astuple(result)
        return result


async def _client(stream: SocketStream, service: MachinesService) -> None:
    # arpyc reads a raw fd from the loop; the duplicate outlives the stream.
    fd = os.dup(stream.extra(SocketAttribute.raw_socket).fileno())
    await stream.aclose()
    conn = listen(fd, service, raw_tty=False)
    await conn.serve_forever()


async def serve(session: Session, *, task_status: TaskStatus[None] = anyio.TASK_STATUS_IGNORED) -> None:
    """Listen until cancelled, beside the control socket."""
    path = places.prepare(session.out) / SOCKET
    path.unlink(missing_ok=True)
    with reachable(path) as name:
        listener = await anyio.create_unix_listener(name)
    path.chmod(0o600)
    service = MachinesService(session)
    task_status.started()
    try:
        await listener.serve(lambda stream: _client(stream, service))
    finally:
        with anyio.CancelScope(shield=True):
            await listener.aclose()
        path.unlink(missing_ok=True)
