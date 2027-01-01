"""systemd's manager over D-Bus, on the socket ``systemctl`` uses as root.

That socket is systemd's own, with no message bus between: it answers
before the bus is up, and while a switch restarts the bus. So there is no
``Hello`` and no match rule, and systemd sends every
signal to it unasked.
"""

from __future__ import annotations

import contextlib
import itertools
from collections.abc import AsyncGenerator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

import anyio
from anyio.abc import SocketStream
from jeepney.auth import BEGIN, make_auth_external
from jeepney.low_level import HeaderFields, Message, MessageType, Parser
from jeepney.wrappers import DBusAddress, new_method_call

from .channel import SystemState, UnitInfo, Verb

PRIVATE_SOCKET = Path("/run/systemd/private")

_BUS_NAME: Final = "org.freedesktop.systemd1"
_MANAGER: Final = "/org/freedesktop/systemd1"
_MANAGER_INTERFACE: Final = "org.freedesktop.systemd1.Manager"
_UNIT_INTERFACE: Final = "org.freedesktop.systemd1.Unit"
_SERVICE_INTERFACE: Final = "org.freedesktop.systemd1.Service"
_PROPERTIES: Final = "org.freedesktop.DBus.Properties"

_SUFFIXES: Final = frozenset(
    {
        ".service",
        ".socket",
        ".target",
        ".device",
        ".mount",
        ".automount",
        ".swap",
        ".timer",
        ".path",
        ".slice",
        ".scope",
    }
)


class ActiveState(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    FAILED = "failed"


UNKNOWN: Final = "unknown"
"""A unit's state when systemd does not say one."""

_BOOTING: Final = frozenset({"initializing", "starting"})
"""``SystemState`` until the boot ends."""

_REOPEN: Final = 0.1
"""Seconds before a closed connection is opened again. Nothing tells when
``daemon-reexec`` serves the socket again."""

_READ: Final = 64 * 1024
_END_OF_LINE: Final = b"\r\n"


DONE: Final = "done"
"""The result of a job that did what it was to do."""


class ManagerError(Exception):
    """systemd refused a call: the D-Bus error's name, and its text."""


class ConnectionClosed(Exception):
    """systemd closed the socket, as ``daemon-reexec`` does."""


def _escaped(path: str) -> str:
    """``systemd-escape --path``: *path* as the name of its unit."""
    parts = "/".join(part for part in path.split("/") if part)
    if not parts:
        return "-"
    return "".join(
        "-"
        if char == "/"
        else char
        if (char.isascii() and char.isalnum()) or char in ":_" or (char == "." and index > 0)
        else "".join(f"\\x{byte:02x}" for byte in char.encode())
        for index, char in enumerate(parts)
    )


def unit_name(name: str) -> str:
    """The unit ``systemctl`` takes *name* for: a path is its mount or device,
    and a name with no unit type is a service. A glob stays as it is."""
    if name.startswith("/"):
        return _escaped(name) + (".device" if name.startswith(("/dev/", "/sys/")) else ".mount")
    if any(char in name for char in "*?[") or Path(name).suffix in _SUFFIXES:
        return name
    return f"{name}.service"


class Manager:
    """One connection: a call at a time, and the news of signals between them."""

    def __init__(self, stream: SocketStream, received: bytes = b"") -> None:
        self._stream = stream
        self._parser = Parser()
        self._parser.add_data(received)
        self._serials = itertools.count(1)
        self._signalled = False
        self._results: dict[str, str] = {}
        """How each job that ended since the connection opened went, by the job's path."""

    async def _receive(self) -> Message:
        message: Message | None = self._parser.get_next_message()
        while message is None:
            try:
                self._parser.add_data(await self._stream.receive(_READ))
            except (anyio.EndOfStream, anyio.BrokenResourceError) as error:
                raise ConnectionClosed from error
            message = self._parser.get_next_message()
        if message.header.message_type is MessageType.signal:
            self._signalled = True
            if message.header.fields.get(HeaderFields.member) == "JobRemoved":
                _, job, _, result = message.body
                self._results[job] = result
        return message

    # The body of a D-Bus reply: its types are the method's signature, on systemd's side.
    async def call(
        self, path: str, interface: str, member: str, signature: str | None = None, body: tuple[Any, ...] = ()
    ) -> tuple[Any, ...]:
        """Call *member*; the values of its reply."""
        serial = next(self._serials)
        message = new_method_call(DBusAddress(path, _BUS_NAME, interface), member, signature, body)
        try:
            await self._stream.send(message.serialise(serial))
        except anyio.BrokenResourceError as error:
            raise ConnectionClosed from error
        while True:
            reply = await self._receive()
            if reply.header.fields.get(HeaderFields.reply_serial) != serial:
                continue
            if reply.header.message_type is MessageType.error:
                raise ManagerError(
                    f"{reply.header.fields.get(HeaderFields.error_name)}: {' '.join(map(str, reply.body))}"
                )
            return tuple(reply.body)

    async def changed(self) -> None:
        """Wait until systemd signalled anything since the last call to this."""
        while not self._signalled:
            await self._receive()
        self._signalled = False

    async def get(self, path: str, interface: str, name: str) -> str:
        """A property whose value is a string."""
        [(_, value)] = await self.call(path, _PROPERTIES, "Get", "ss", (interface, name))
        return str(value)

    async def unit_path(self, unit: str) -> str:
        # `LoadUnit`, not `GetUnit`: that one refuses a unit nothing holds in memory.
        [path] = await self.call(_MANAGER, _MANAGER_INTERFACE, "LoadUnit", "s", (unit_name(unit),))
        return str(path)

    async def unit_state(self, unit: str) -> str:
        """``ActiveState`` of *unit*. One that is not there is ``inactive``, as it is to ``systemctl``."""
        return await self.get(await self.unit_path(unit), _UNIT_INTERFACE, "ActiveState")

    async def main_pid(self, unit: str) -> int:
        """``MainPID`` of the service *unit*; 0 while it has no main process."""
        path = await self.unit_path(unit)
        [(_, value)] = await self.call(path, _PROPERTIES, "Get", "ss", (_SERVICE_INTERFACE, "MainPID"))
        return int(value)

    async def queue(self, verb: Verb, unit: str) -> str:
        """Queue *verb* on *unit* and return the job's path, before the job runs, as ``systemctl --no-block``.

        Mode ``replace``, as ``systemctl``: the job replaces a conflicting one in the queue.
        """
        [job] = await self.call(_MANAGER, _MANAGER_INTERFACE, verb, "ss", (unit_name(unit), "replace"))
        return str(job)

    async def result(self, job: str) -> str:
        """Wait until *job*, queued on this connection, ends; systemd's word for how: `DONE`, ``failed``, ..."""
        while job not in self._results:
            await self._receive()
        return self._results.pop(job)

    async def run(self, unit: str, properties: Sequence[tuple[str, tuple[str, Any]]]) -> str:
        """Start the transient *unit* that *properties* describe; the job's path."""
        auxiliary: list[tuple[str, list[tuple[str, tuple[str, Any]]]]] = []
        body = (unit_name(unit), "fail", list(properties), auxiliary)
        [job] = await self.call(_MANAGER, _MANAGER_INTERFACE, "StartTransientUnit", "ssa(sv)a(sa(sv))", body)
        return str(job)

    async def kill(self, unit: str, signum: int) -> None:
        """Send *signum* to every process of *unit*, as ``systemctl kill``. systemd then handles the exit."""
        await self.call(_MANAGER, _MANAGER_INTERFACE, "KillUnit", "ssi", (unit_name(unit), "all", int(signum)))

    async def reload(self) -> None:
        """Read every unit file again, as ``systemctl daemon-reload``; returns when systemd has."""
        await self.call(_MANAGER, _MANAGER_INTERFACE, "Reload")

    async def units(self, pattern: str = "*", states: tuple[str, ...] = ()) -> list[UnitInfo]:
        """The loaded units whose name matches *pattern*, in one of *states* or in any."""
        body = (list(states), [unit_name(pattern)])
        [rows] = await self.call(_MANAGER, _MANAGER_INTERFACE, "ListUnitsByPatterns", "asas", body)
        return [
            {"name": name, "load": load, "active": active, "sub": sub, "description": description}
            for name, description, load, active, sub, *_ in sorted(rows)
        ]

    async def jobs(self) -> list[str]:
        """The units with a job in the queue, running or waiting."""
        return [unit for unit, _ in await self._jobs()]

    async def jobs_now(self) -> list[str]:
        """The units whose job runs; every unit with a job, when none runs."""
        jobs = await self._jobs()
        return [unit for unit, state in jobs if state == "running"] or [unit for unit, _ in jobs]

    async def _jobs(self) -> list[tuple[str, str]]:
        """Each job in the queue: its unit, and ``running`` or ``waiting``."""
        [rows] = await self.call(_MANAGER, _MANAGER_INTERFACE, "ListJobs")
        return [(unit, state) for _, unit, _, state, *_ in rows]


@asynccontextmanager
async def connect(socket: Path = PRIVATE_SOCKET) -> AsyncGenerator[Manager]:
    try:
        stream = await anyio.connect_unix(socket)
    except OSError as error:
        raise ConnectionClosed(f"{socket}: {error}") from error
    async with stream:
        yield Manager(stream, await _login(stream))


async def _login(stream: SocketStream) -> bytes:
    """Log in as this process's user; what systemd said after its `OK`.

    `BEGIN` goes with the login, as systemd's own client sends it. After the
    answer it can reach systemd in one read with the first call, which then
    waits unread for the next byte: measured, a call that hangs. So a signal
    can follow the `OK` in the same piece.
    """
    answer = b""
    try:
        await stream.send(b"\0" + make_auth_external() + BEGIN)
        while _END_OF_LINE not in answer:
            answer += await stream.receive()
    except (anyio.EndOfStream, anyio.BrokenResourceError) as error:
        raise ConnectionClosed from error
    line, _, rest = answer.partition(_END_OF_LINE)
    if not line.startswith(b"OK "):
        raise ManagerError(f"systemd refused the login: {line.decode(errors='replace')}")
    return rest


async def unit_state(unit: str, socket: Path = PRIVATE_SOCKET) -> str:
    """``ActiveState`` of *unit*, or `UNKNOWN` for a name systemd refuses."""
    async with connect(socket) as manager:
        try:
            return await manager.unit_state(unit)
        except ManagerError:
            return UNKNOWN


async def wait_unit(
    unit: str,
    timeout: float,
    socket: Path = PRIVATE_SOCKET,
    states: Collection[str] = (ActiveState.ACTIVE, ActiveState.FAILED),
) -> str:
    """Wait up to *timeout* until *unit* is in one of *states*; its state then.

    The state is read again at each signal, whatever it is about: a unit
    changes its state only with one, and a read costs less than knowing
    which signal concerns an alias, or a unit that does not exist yet.
    """
    state = UNKNOWN
    with anyio.move_on_after(timeout):
        while True:
            with contextlib.suppress(ConnectionClosed):  # `daemon-reexec`: opened again below.
                async with connect(socket) as manager:
                    while True:
                        try:
                            state = await manager.unit_state(unit)
                        except ManagerError:
                            return UNKNOWN
                        if state in states:
                            return state
                        await manager.changed()
            await anyio.sleep(_REOPEN)
    return state


async def system_state(timeout: float, socket: Path = PRIVATE_SOCKET) -> SystemState:
    """Wait up to *timeout* for the boot to end; how it went, what failed and what still starts."""
    state = "starting"
    failed: tuple[str, ...] = ()
    starting: tuple[str, ...] = ()
    with anyio.move_on_after(timeout):
        while state in _BOOTING:
            with contextlib.suppress(ConnectionClosed):
                async with connect(socket) as manager:
                    while (state := await manager.get(_MANAGER, _MANAGER_INTERFACE, "SystemState")) in _BOOTING:
                        await manager.changed()
                    break
            await anyio.sleep(_REOPEN)
    if state != "running":
        failed = tuple(unit["name"] for unit in await list_units("*", (ActiveState.FAILED,), socket))
    if state in _BOOTING:
        async with connect(socket) as manager:
            starting = tuple(sorted(await manager.jobs_now()))
    return {"state": state, "failed": failed, "starting": starting}


async def list_units(pattern: str, states: tuple[str, ...] = (), socket: Path = PRIVATE_SOCKET) -> list[UnitInfo]:
    async with connect(socket) as manager:
        return await manager.units(pattern, states)


async def queue(verb: Verb, unit: str, socket: Path = PRIVATE_SOCKET) -> str:
    """Queue *verb* on *unit*; the job's path. See :meth:`Manager.queue`."""
    async with connect(socket) as manager:
        return await manager.queue(verb, unit)


async def finish(verb: Verb, unit: str, timeout: float, socket: Path = PRIVATE_SOCKET) -> str:
    """Queue *verb* on *unit* and wait for the job to end, as ``systemctl`` does; how it went.

    One connection for both: systemd says a job's end once, to who is connected then.
    """
    with anyio.fail_after(timeout):
        async with connect(socket) as manager:
            return await manager.result(await manager.queue(verb, unit))


async def wait_no_jobs(timeout: float, socket: Path = PRIVATE_SOCKET) -> tuple[str, ...]:
    """Wait up to *timeout* until systemd's queue holds no job; the units that still have one."""
    left: tuple[str, ...] = (UNKNOWN,)
    with anyio.move_on_after(timeout):
        while True:
            with contextlib.suppress(ConnectionClosed):
                async with connect(socket) as manager:
                    while left := tuple(sorted(await manager.jobs())):
                        await manager.changed()
                    return ()
            await anyio.sleep(_REOPEN)
    return left


def transient(
    program: str,
    argv: Sequence[str],
    env: Mapping[str, str],
    cwd: str | None = None,
    user: str | None = None,
    output: str | None = None,
) -> list[tuple[str, tuple[str, Any]]]:
    """The properties of a transient service that runs *program* with *argv*."""
    properties: list[tuple[str, tuple[str, Any]]] = [
        ("Description", ("s", " ".join(argv))),
        # `exec`: the start job fails when the program cannot be started.
        ("Type", ("s", "exec")),
        ("ExecStart", ("a(sasb)", [(program, list(argv), False)])),
        ("Environment", ("as", [f"{name}={value}" for name, value in env.items()])),
        # A name can be used again once its process is gone, whatever it exited with.
        ("CollectMode", ("s", "inactive-or-failed")),
    ]
    if cwd is not None:
        properties.append(("WorkingDirectory", ("s", cwd)))
    if user is not None:
        properties.append(("User", ("s", user)))
    if output is not None:
        properties += [(f"Standard{stream}FileToAppend", ("s", output)) for stream in ("Output", "Error")]
    return properties


async def run(
    unit: str, properties: Sequence[tuple[str, tuple[str, Any]]], timeout: float, socket: Path = PRIVATE_SOCKET
) -> str:
    """Start a transient unit and wait for its start job to end; how it went."""
    with anyio.fail_after(timeout):
        async with connect(socket) as manager:
            return await manager.result(await manager.run(unit, properties))


async def kill(unit: str, signum: int, socket: Path = PRIVATE_SOCKET) -> None:
    async with connect(socket) as manager:
        await manager.kill(unit, signum)


async def reload(socket: Path = PRIVATE_SOCKET) -> None:
    async with connect(socket) as manager:
        await manager.reload()


async def main_pid(unit: str, socket: Path = PRIVATE_SOCKET) -> int:
    async with connect(socket) as manager:
        return await manager.main_pid(unit)


async def poweroff(socket: Path = PRIVATE_SOCKET) -> None:
    """Queue the power-off, as ``systemctl poweroff`` does: every unit stops
    first. The manager's own ``PowerOff`` stops none."""
    await _isolate("poweroff.target", socket)


async def reboot(socket: Path = PRIVATE_SOCKET) -> None:
    """Queue the reboot, as ``systemctl reboot`` does."""
    await _isolate("reboot.target", socket)


async def _isolate(target: str, socket: Path) -> None:
    async with connect(socket) as manager:
        await manager.call(_MANAGER, _MANAGER_INTERFACE, "StartUnit", "ss", (target, "replace-irreversibly"))
