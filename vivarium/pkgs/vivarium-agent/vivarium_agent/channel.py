"""What the host and the guest agent say to each other: the ready line and
the shapes of the agent's replies.

Apart from `agent`, so the host never imports the agent's module and what
only the guest needs (dinit-client). A caller that resolves the runner in
a Python set of its own, as pynixd does, has no dinit-client.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol, TypedDict

AGENT_READY = "vivarium-agent: ready"
"""Printed on the guest console once the agent is reading its device; the
host waits for this line to know a guest has finished booting, and
connects the moment it sees it.  Nothing may be printed before the line
is set up, or the first request races the setup and is lost."""


class Verb(StrEnum):
    """A systemd manager method that queues a job on one unit."""

    START = "StartUnit"
    STOP = "StopUnit"
    RESTART = "RestartUnit"
    RELOAD = "ReloadUnit"


class UnitInfo(TypedDict):
    """One unit systemd has loaded, in the words of ``systemctl list-units``."""

    name: str
    load: str
    active: str
    sub: str
    description: str


class SystemState(TypedDict):
    """How a guest's boot ended: ``systemctl is-system-running``'s word
    (``running``, ``degraded``, ...) and the units or services that failed.
    ``starting`` is a boot that did not end within the timeout."""

    state: str
    failed: tuple[str, ...]
    """A tuple: arpyc carries a list as one."""
    starting: tuple[str, ...]
    """What the boot still waits for, when the state is ``starting``: the
    units or services whose start runs. Each one that waits its turn, when
    none runs."""


class ProcessInfo(TypedDict):
    """One process in the guest."""

    pid: int
    ppid: int
    name: str
    cmdline: str
    """:attr:`argv` with a space between; empty for a kernel thread and a zombie."""
    argv: tuple[str, ...]


class FileKind(StrEnum):
    """What a path is."""

    FILE = "file"
    DIRECTORY = "directory"
    SYMLINK = "symlink"
    SOCKET = "socket"
    FIFO = "fifo"
    BLOCK = "block"
    CHARACTER = "character"


class FileInfo(TypedDict):
    """What ``stat`` says of a path in the guest."""

    kind: str
    """A :class:`FileKind`: arpyc carries a member as its value."""
    size: int
    mode: int
    """The permission bits alone, such as ``0o644``."""
    uid: int
    gid: int
    inode: int
    mtime: float


class MountInfo(TypedDict):
    """One mount in the guest."""

    path: str
    device: str
    filesystem: str
    options: tuple[str, ...]


class AddressInfo(TypedDict):
    """One address of a device in the guest."""

    address: str
    prefix: int
    family: int
    """4 or 6."""
    tentative: bool
    """An IPv6 address that duplicate address detection still holds back: nothing can use it yet."""


class DeviceInfo(TypedDict):
    """One network device in the guest."""

    name: str
    mac: str
    mtu: int
    up: bool
    """Set up by the guest; :attr:`carrier` says whether the cable is live."""
    carrier: bool
    addresses: tuple[AddressInfo, ...]


class UnixSocketInfo(TypedDict):
    """One Unix socket in the guest that has the path asked for."""

    listening: bool
    """``False`` for the server's end of a connection a client made."""
    pids: tuple[int, ...]
    """The processes that hold it open."""


class HttpAnswer(TypedDict):
    """What an HTTP server in, or reached from, the guest answered."""

    status: int
    headers: dict[str, str]
    """By name in lower case."""
    body: bytes


class AgentRpc(Protocol):
    """The agent's methods as the host calls them: `agent.Agent`'s
    ``exposed_*``, by name. `tests/test_channel.py` holds the two together."""

    async def run(self, command: str, timeout: float, env: dict[str, str] | None) -> tuple[int, str, str]: ...
    async def system_state(self, timeout: float) -> SystemState: ...
    async def poweroff(self) -> None: ...
    async def reboot(self) -> None: ...
    async def unit_state(self, unit: str) -> str: ...
    async def wait_unit(self, unit: str, timeout: float) -> str: ...
    async def wait_unit_ended(self, unit: str, timeout: float) -> str: ...
    async def unit_info(self, unit: str) -> dict[str, str]: ...
    async def queue_unit(self, verb: Verb, unit: str) -> str: ...
    async def finish_unit(self, verb: Verb, unit: str, timeout: float) -> str: ...
    async def run_unit(
        self,
        unit: str,
        argv: tuple[str, ...],
        env: dict[str, str],
        cwd: str | None,
        user: str | None,
        output: str | None,
        timeout: float,
    ) -> str: ...
    async def main_pid(self, unit: str) -> int: ...
    async def kill_unit(self, unit: str, signum: int) -> None: ...
    async def daemon_reload(self) -> None: ...
    async def list_units(self, pattern: str) -> list[UnitInfo]: ...
    async def wait_no_jobs(self, timeout: float) -> tuple[str, ...]: ...
    async def listening(self) -> list[int]: ...
    async def connections(self, port: int) -> int: ...
    async def unix_sockets(self, path: str) -> tuple[UnixSocketInfo, ...]: ...
    async def processes(self) -> list[ProcessInfo]: ...
    async def process_alive(self, pid: int) -> bool: ...
    async def signal_process(self, pid: int, signum: int) -> None: ...
    async def process_environment(self, pid: int) -> dict[str, str]: ...
    async def process_program(self, pid: int) -> str: ...
    async def exists(self, path: str) -> bool: ...
    async def read_file(self, path: str) -> bytes: ...
    async def write_file(self, path: str, data: bytes, mode: int, parents: int) -> None: ...
    async def append_file(self, path: str, data: bytes) -> None: ...
    async def file_info(self, path: str, follow: bool) -> FileInfo: ...  # noqa: FBT001 -- arpyc passes it positionally
    async def read_link(self, path: str) -> str: ...
    async def resolve_path(self, path: str) -> str: ...
    async def list_directory(self, path: str) -> tuple[str, ...]: ...
    async def make_directory(self, path: str, mode: int) -> None: ...
    async def remove_path(self, path: str, recursive: bool) -> None: ...  # noqa: FBT001 -- arpyc passes it positionally
    async def rename_path(self, path: str, target: str) -> None: ...
    async def set_mode(self, path: str, mode: int) -> None: ...
    async def set_owner(self, path: str, user: str | int, group: str | int | None, recursive: bool) -> None: ...  # noqa: FBT001 -- arpyc passes it positionally
    async def copy_path(self, source: str, target: str) -> None: ...
    async def make_link(self, path: str, target: str) -> None: ...
    async def find_paths(self, path: str, pattern: str, kind: str | None, depth: int | None) -> tuple[str, ...]: ...
    async def mounts(self) -> tuple[MountInfo, ...]: ...
    async def devices(self) -> tuple[DeviceInfo, ...]: ...
    async def lookup(self, name: str) -> tuple[str, ...]: ...
    async def http(
        self,
        url: str,
        method: str,
        headers: dict[str, str],
        body: bytes | None,
        unix: str | None,
        roots: str | None,
        timeout: float,
    ) -> HttpAnswer: ...
    async def exchange(
        self,
        address: str,
        port: int,
        data: bytes,
        udp: bool,
        device: str | None,
        timeout: float,  # noqa: FBT001 -- arpyc passes it positionally
    ) -> bytes: ...
    async def drop_caches(self, what: int) -> None: ...
    async def journal(self, unit: str | None, lines: int) -> str: ...
    async def messages(
        self, unit: str | None, pattern: str | None, since: float | None, invocation: str | None
    ) -> tuple[str, ...]: ...
    async def wait_message(self, unit: str | None, pattern: str, since: float | None, timeout: float) -> str | None: ...
    async def relay(self, path: str, method: str, args: tuple[object, ...], kwargs: dict[str, object]) -> object: ...
