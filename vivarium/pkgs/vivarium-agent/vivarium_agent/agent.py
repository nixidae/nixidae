"""The in-guest half of the control channel.

Started by the ``vivarium-agent`` systemd unit, this serves arpyc on a serial
line -- the other end of which is a socketpair held by the host runner.
Commands therefore work before (and without) any guest networking,
including inside a Nix build sandbox.

Commands run with ``/run/current-system/sw/bin`` on ``PATH``, so whatever
a test's NixOS config puts in ``environment.systemPackages`` is callable.
A command runs in a thread, so the channel still carries other calls
while it runs.
"""

from __future__ import annotations

import contextlib
import errno
import os
import shutil
import signal
import socket
import subprocess
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path

import anyio
import anyio.to_thread
import psutil
from anyio.abc import SocketAttribute
from dinit_client import DinitClient
from dinit_client.protocol import ServiceState, ServiceStatus, ShutdownType, StoppedReason

from . import cloud, files, journal, network, systemd
from .arpyc import AsyncConnection, Service, connect, listen
from .channel import (
    AGENT_READY,
    DeviceInfo,
    FileInfo,
    HttpAnswer,
    MountInfo,
    ProcessInfo,
    SystemState,
    UnitInfo,
    UnixSocketInfo,
    Verb,
)


class Init(StrEnum):
    """PID 1, as the unit or service that starts the agent names it."""

    SYSTEMD = "systemd"
    DINIT = "dinit"


TTY = os.environ.get("VIVARIUM_AGENT_DEVICE", "/dev/ttyS0")
"""Where the host is listening.  ttyS0 under UML.  Under QEMU the console
takes ttyS0 -- a stock kernel prints there from its first line, before any
virtio driver exists -- and the agent gets a virtio-serial port instead."""
INIT = Init(os.environ.get("VIVARIUM_INIT", Init.SYSTEMD))
DINIT_SOCKET = os.environ.get("VIVARIUM_DINIT_SOCKET", "/run/dinitctl")
DINIT_BOOT = "boot"
"""The service dinix makes depend on, or wait for, every other one."""
_DINIT_FAILED = frozenset(
    {StoppedReason.DEPFAILED, StoppedReason.FAILED, StoppedReason.EXECFAILED, StoppedReason.TIMEDOUT}
)

GUEST_PATH = os.environ.get("VIVARIUM_GUEST_PATH", "/run/current-system/sw/bin:/run/current-system/sw/sbin")
"""Another distribution's guest has no /run/current-system, and sets its
own; see modules/image-guest.nix."""


KILL_WAIT = 5.0
"""Seconds to read what a killed command left in its pipes. Well inside the
10 s the host adds over a command's timeout, so the host hears the timeout."""


OOM_SCORE_ADJ = Path("/proc/self/oom_score_adj")
OOM_PROTECTED = -1000

_AT_DEFAULT_OOM_SCORE = '{ echo 0 > /proc/self/oom_score_adj; } 2>/dev/null; exec /bin/sh -c "$1"'
"""The shell around a command: it leaves the agent's protected OOM score,
then runs the command unchanged. A test's workload must stay killable, and
`preexec_fn` is not safe in the agent's threads."""


def _sh(command: str, timeout: float, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run *command* in a process group of its own.

    At *timeout* the whole group gets SIGKILL, so a pipeline or a child in
    the background stops too, and a builtin `TimeoutError` carries the
    output so far to the host.
    """
    with subprocess.Popen(  # noqa: S603 -- running the host's command is the agent's job
        ["/bin/sh", "-c", _AT_DEFAULT_OOM_SCORE, "sh", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        # A console log or a binary file is no UTF-8. Strict decoding raised
        # in the agent and lost the exit code; this marks each bad byte as \xff.
        errors="backslashreplace",
        process_group=0,
        # PATH last: the guest's own is what makes `environment.systemPackages`
        # callable, and a caller that sets PATH here would break every later
        # command in ways that read as a missing package. `dict(a, **b)` cannot
        # do this -- a `PATH` in *env* would collide with the keyword.
        env={**os.environ, **(env or {}), "PATH": GUEST_PATH},
    ) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Empty when only a descendant that left the group holds the pipes.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            try:
                out, err = proc.communicate(timeout=KILL_WAIT)
            except subprocess.TimeoutExpired:
                # A descendant that left the group still holds the pipes.
                out, err = "", f"(no output: a process outside the group held it open past {KILL_WAIT:g}s)"
            said = (out + err).rstrip("\n")
            raise TimeoutError(f"ran past its {timeout:g}s timeout; its process group got SIGKILL\n{said}") from None
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


async def _sh_thread(command: str, timeout: float) -> subprocess.CompletedProcess[str]:
    """`_sh` in a thread, so the channel goes on answering while it runs."""
    return await anyio.to_thread.run_sync(_sh, command, timeout, None)


def _listening() -> list[int]:
    sockets = psutil.net_connections("tcp")
    return sorted({sock.laddr.port for sock in sockets if sock.status == psutil.CONN_LISTEN})


def _processes() -> list[ProcessInfo]:
    found: list[ProcessInfo] = []
    for process in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
        info = process.info
        # None for a zombie, which has no command line left.
        argv = tuple(info["cmdline"] or ())
        found.append(
            {
                "pid": info["pid"],
                "ppid": info["ppid"] or 0,
                "name": info["name"] or "",
                "cmdline": " ".join(argv).strip(),
                "argv": argv,
            }
        )
    return sorted(found, key=lambda one: one["pid"])


def _alive(pid: int) -> bool:
    try:
        status: str = psutil.Process(pid).status()
    except psutil.NoSuchProcess:
        return False
    return status != psutil.STATUS_ZOMBIE


def _environment(pid: int) -> dict[str, str]:
    # Not psutil's: its NoSuchProcess does not cross the channel, and an OSError does.
    pairs = (entry.partition(b"=") for entry in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"))
    return {os.fsdecode(name): os.fsdecode(value) for name, sep, value in pairs if sep}


DROP_CACHES = Path("/proc/sys/vm/drop_caches")


def _drop_caches(what: int) -> None:
    # The kernel drops clean pages only.
    if what & 1:
        os.sync()
    DROP_CACHES.write_text(str(what))


def _systemd(call: str) -> None:
    if INIT is not Init.SYSTEMD:
        raise RuntimeError(f"{call} asks systemd, and this guest's init is {INIT}")


def _dinit_failed(status: ServiceStatus) -> bool:
    if status.state is not ServiceState.STOPPED:
        return False
    # A process that ended by itself: dinit says TERMINATED whatever its
    # status, so only an exit 0 is clean (dinitctl: "terminated; exited -
    # status 1").
    if status.stop_reason is StoppedReason.TERMINATED:
        # si_code and si_status from protocol 5, exit_status before it.
        clean = (status.si_code, status.si_status) == (os.CLD_EXITED, 0) or status.exit_status == 0
        return not clean
    return status.stop_reason in _DINIT_FAILED


async def _dinit_state(timeout: float) -> SystemState:
    """dinit's answer to `exposed_system_state`: the boot service started,
    gave up or is still starting, and every service that stopped for a failure."""
    async with DinitClient.connect(DINIT_SOCKET) as client:
        # Before the status: the handle it opens is what makes dinit send
        # boot's events, so no change falls between the read and the wait.
        events = client.subscribe()
        boot = await client.status(DINIT_BOOT)
        with anyio.move_on_after(timeout):
            while boot.state is not ServiceState.STARTED and boot.target_state is ServiceState.STARTED:
                await events.receive()
                boot = await client.status(DINIT_BOOT)
        services = await client.list_services()
    failed = tuple(sorted(name for name, status in services.items() if _dinit_failed(status)))
    if boot.state is ServiceState.STARTED:
        return {"state": "degraded" if failed else "running", "failed": failed, "starting": ()}
    if boot.target_state is not ServiceState.STARTED:
        return {"state": "failed", "failed": failed, "starting": ()}
    starting = (name for name, status in services.items() if status.state is ServiceState.STARTING)
    return {"state": "starting", "failed": failed, "starting": tuple(sorted(starting))}


class Agent(Service):
    """What the host may ask this guest to do."""

    def on_disconnect(self, conn: AsyncConnection) -> None:
        print("vivarium-agent: host disconnected", flush=True)

    async def exposed_run(
        self,
        command: str,
        timeout: float = 900,
        env: dict[str, str] | None = None,
    ) -> tuple[int, str, str]:
        """Run a shell command; returns (exit code, stdout, stderr), each
        stream without its trailing newlines.

        *env* is added to this one command's environment.  The same
        argument on both backends -- UML could pass a variable on the
        kernel command line and QEMU has no equivalent, so neither does.

        In a thread, so the channel goes on reading while it runs: a
        command that calls the host's cloud API waits on a reply this
        channel carries (nixidae/nixidae#1408).

        Past *timeout* it raises `TimeoutError`; see `_sh`.
        """
        done = await anyio.to_thread.run_sync(_sh, command, timeout, env)
        return done.returncode, done.stdout.rstrip("\n"), done.stderr.rstrip("\n")

    async def exposed_system_state(self, timeout: float = 180) -> SystemState:
        """Wait up to *timeout* for the boot to end, then say how it went."""
        if INIT is Init.DINIT:
            return await _dinit_state(timeout)
        return await systemd.system_state(timeout)

    async def exposed_poweroff(self) -> None:
        """Begin an orderly power-off. It returns before the guest is down."""
        if INIT is Init.DINIT:
            async with DinitClient.connect(DINIT_SOCKET) as client:
                await client.shutdown(ShutdownType.POWEROFF)
            return
        await systemd.poweroff()

    async def exposed_reboot(self) -> None:
        """Begin an orderly reboot. It returns before the guest is down."""
        _systemd("reboot")
        await systemd.reboot()

    async def exposed_unit_state(self, unit: str) -> str:
        """ActiveState of *unit*, or ``unknown`` if systemd won't say."""
        _systemd("unit_state")
        return await systemd.unit_state(unit)

    async def exposed_wait_unit(self, unit: str, timeout: float) -> str:
        """Wait up to *timeout* until *unit* is active or failed; its ActiveState then."""
        _systemd("wait_unit")
        return await systemd.wait_unit(unit, timeout)

    async def exposed_wait_unit_ended(self, unit: str, timeout: float) -> str:
        """Wait up to *timeout* until *unit* is inactive or failed; its ActiveState then."""
        _systemd("wait_unit_ended")
        ended = (systemd.ActiveState.INACTIVE, systemd.ActiveState.FAILED)
        return await systemd.wait_unit(unit, timeout, states=ended)

    async def exposed_queue_unit(self, verb: str, unit: str) -> str:
        """Queue a start, stop or restart (:class:`~vivarium_agent.channel.Verb`) of *unit*; the job's path."""
        _systemd("queue_unit")
        return await systemd.queue(Verb(verb), unit)

    async def exposed_finish_unit(self, verb: str, unit: str, timeout: float) -> str:
        """`exposed_queue_unit`, then wait up to *timeout* for the job to end; systemd's word for how it went."""
        _systemd("finish_unit")
        return await systemd.finish(Verb(verb), unit, timeout)

    async def exposed_run_unit(
        self,
        unit: str,
        argv: tuple[str, ...],
        env: dict[str, str],
        cwd: str | None,
        user: str | None,
        output: str | None,
        timeout: float,
    ) -> str:
        """Start *argv* as the transient service *unit*; how its start job went. See `systemd.transient`."""
        _systemd("run_unit")
        program = shutil.which(argv[0], path=GUEST_PATH)
        if program is None:
            raise FileNotFoundError(errno.ENOENT, f"no program {argv[0]!r} on the guest's PATH ({GUEST_PATH})")
        properties = systemd.transient(program, argv, {"PATH": GUEST_PATH, **env}, cwd, user, output)
        return await systemd.run(unit, properties, timeout)

    async def exposed_main_pid(self, unit: str) -> int:
        """``MainPID`` of the service *unit*; 0 while it has no main process."""
        _systemd("main_pid")
        return await systemd.main_pid(unit)

    async def exposed_kill_unit(self, unit: str, signum: int) -> None:
        """Send *signum* to every process of *unit*."""
        _systemd("kill_unit")
        await systemd.kill(unit, signum)

    async def exposed_daemon_reload(self) -> None:
        """Read every unit file again; returns when systemd has."""
        _systemd("daemon_reload")
        await systemd.reload()

    async def exposed_unit_info(self, unit: str) -> dict[str, str]:
        """Every property ``systemctl show`` reports for *unit*.

        From `systemctl` and not over D-Bus: a nixos-test script compares
        these with the text `systemctl` gives a time, a list or a size.
        """
        _systemd("unit_info")
        out = (await _sh_thread(f"systemctl show --no-pager -- {unit!r}", 30)).stdout
        pairs = (line.partition("=") for line in out.strip().splitlines())
        return {key: value for key, sep, value in pairs if sep}

    async def exposed_list_units(self, pattern: str = "*") -> list[UnitInfo]:
        """Units matching *pattern*, one dict per systemctl column."""
        _systemd("list_units")
        return await systemd.list_units(pattern)

    async def exposed_wait_no_jobs(self, timeout: float) -> tuple[str, ...]:
        """Wait up to *timeout* until no unit has a job; those that still have one."""
        _systemd("wait_no_jobs")
        return await systemd.wait_no_jobs(timeout)

    async def exposed_listening(self) -> list[int]:
        """Ports this guest has a TCP socket listening on.

        The forwards themselves are `vivarium.inbound`, so this is here to
        say what is reachable and what came up somewhere nothing is
        listening for it.
        """
        return await anyio.to_thread.run_sync(_listening)

    async def exposed_connections(self, port: int) -> int:
        """How many TCP connections to the guest's own *port* are open."""
        return await anyio.to_thread.run_sync(network.connections, port)

    async def exposed_unix_sockets(self, path: str) -> tuple[UnixSocketInfo, ...]:
        """The Unix sockets named *path*; see `network.unix_sockets`."""
        return await anyio.to_thread.run_sync(network.unix_sockets, path)

    async def exposed_processes(self) -> list[ProcessInfo]:
        """Every process in this guest: pid, ppid, name and command line."""
        return await anyio.to_thread.run_sync(_processes)

    async def exposed_process_alive(self, pid: int) -> bool:
        """Whether *pid* runs. A zombie does not."""
        return await anyio.to_thread.run_sync(_alive, pid)

    async def exposed_signal_process(self, pid: int, signum: int) -> None:
        """Send *signum* to *pid*. A zombie is gone, as :meth:`exposed_process_alive` says."""
        if not await anyio.to_thread.run_sync(_alive, pid):
            raise ProcessLookupError(errno.ESRCH, os.strerror(errno.ESRCH))
        os.kill(pid, signum)

    async def exposed_process_environment(self, pid: int) -> dict[str, str]:
        """The environment *pid* started with."""
        return await anyio.to_thread.run_sync(_environment, pid)

    async def exposed_process_program(self, pid: int) -> str:
        """The file *pid* executes."""
        return str(await anyio.Path(f"/proc/{pid}/exe").readlink())

    async def exposed_exists(self, path: str) -> bool:
        """Whether *path* is there. A symlink to nothing is not."""
        return await anyio.Path(path).exists()

    async def exposed_read_file(self, path: str) -> bytes:
        """All of *path*."""
        return await anyio.Path(path).read_bytes()

    async def exposed_write_file(self, path: str, data: bytes, mode: int, parents: int) -> None:
        """Make *path* hold *data*; see `files.write`."""
        await anyio.to_thread.run_sync(files.write, Path(path), data, mode, parents)

    async def exposed_append_file(self, path: str, data: bytes) -> None:
        """Add *data* at the end of *path*."""
        await anyio.to_thread.run_sync(files.append, Path(path), data)

    async def exposed_file_info(self, path: str, follow: bool) -> FileInfo:  # noqa: FBT001 -- arpyc passes it positionally
        """What `stat` says of *path*."""
        return await anyio.to_thread.run_sync(lambda: files.info(Path(path), follow=follow))

    async def exposed_read_link(self, path: str) -> str:
        """What the symlink *path* names, as written."""
        return str(await anyio.Path(path).readlink())

    async def exposed_resolve_path(self, path: str) -> str:
        """*path* with every symlink followed, to something that is there."""
        return str(await anyio.Path(path).resolve(strict=True))

    async def exposed_list_directory(self, path: str) -> tuple[str, ...]:
        """The names in the directory *path*, sorted."""
        return tuple(sorted(await anyio.to_thread.run_sync(os.listdir, path)))

    async def exposed_make_directory(self, path: str, mode: int) -> None:
        """Make *path* a directory; see `files.make_directory`."""
        await anyio.to_thread.run_sync(files.make_directory, Path(path), mode)

    async def exposed_remove_path(self, path: str, recursive: bool) -> None:  # noqa: FBT001 -- arpyc passes it positionally
        """Remove *path*; see `files.remove`."""
        await anyio.to_thread.run_sync(lambda: files.remove(Path(path), recursive=recursive))

    async def exposed_rename_path(self, path: str, target: str) -> None:
        """Give *path* the name *target*, in place of what has it."""
        await anyio.Path(path).replace(target)

    async def exposed_set_mode(self, path: str, mode: int) -> None:
        """Give *path* the permission bits *mode*."""
        await anyio.Path(path).chmod(mode)

    async def exposed_set_owner(self, path: str, user: str | int, group: str | int | None, recursive: bool) -> None:  # noqa: FBT001 -- arpyc passes it positionally
        """Give *path* to *user* and *group*; see `files.own`."""
        await anyio.to_thread.run_sync(lambda: files.own(Path(path), user, group, recursive=recursive))

    async def exposed_copy_path(self, source: str, target: str) -> None:
        """Copy *source* to *target*; see `files.copy`."""
        await anyio.to_thread.run_sync(files.copy, Path(source), Path(target))

    async def exposed_make_link(self, path: str, target: str) -> None:
        """Make *path* a symlink to *target*; see `files.link`."""
        await anyio.to_thread.run_sync(files.link, Path(path), target)

    async def exposed_find_paths(self, path: str, pattern: str, kind: str | None, depth: int | None) -> tuple[str, ...]:
        """The paths under *path*; see `files.find`."""
        return await anyio.to_thread.run_sync(files.find, Path(path), pattern, kind, depth)

    async def exposed_mounts(self) -> tuple[MountInfo, ...]:
        """Every mount in this guest."""
        return await anyio.to_thread.run_sync(files.mounts)

    async def exposed_devices(self) -> tuple[DeviceInfo, ...]:
        """Every network device, with its addresses."""
        return await anyio.to_thread.run_sync(network.devices, network.IF_INET6)

    async def exposed_lookup(self, name: str) -> tuple[str, ...]:
        """The addresses this guest's resolver gives *name*."""
        return await network.lookup(name)

    async def exposed_http(
        self,
        url: str,
        method: str,
        headers: dict[str, str],
        body: bytes | None,
        unix: str | None,
        roots: str | None,
        timeout: float,
    ) -> HttpAnswer:
        """Make one HTTP request from this guest; see `web.request`."""
        # Here and not at the top: `http.client` and `ssl` are 4.5 MiB in each guest, and few tests ask.
        from . import web  # noqa: PLC0415 -- see above

        return await anyio.to_thread.run_sync(web.request, url, method, headers, body, unix, roots, timeout)

    async def exposed_exchange(
        self,
        address: str,
        port: int,
        data: bytes,
        udp: bool,  # noqa: FBT001 -- arpyc passes it positionally
        device: str | None,
        timeout: float,
    ) -> bytes:
        """Send *data* to *address*; see `network.exchange`."""
        return await anyio.to_thread.run_sync(
            lambda: network.exchange(address, port, data, udp=udp, device=device, timeout=timeout)
        )

    async def exposed_drop_caches(self, what: int) -> None:
        """Free clean cache as ``/proc/sys/vm/drop_caches`` takes *what*:
        1 for pages, 2 for dentries and inodes, 3 for both."""
        await anyio.to_thread.run_sync(_drop_caches, what)

    async def exposed_journal(self, unit: str | None = None, lines: int = 50) -> str:
        """Tail of the journal, optionally restricted to one unit."""
        _systemd("journal")
        scope = f"-u {unit!r}" if unit else ""
        return (await _sh_thread(f"journalctl --no-pager -n {lines:d} {scope}", 30)).stdout.rstrip()

    async def exposed_messages(
        self, unit: str | None, pattern: str | None, since: float | None, invocation: str | None
    ) -> tuple[str, ...]:
        """The journal's messages; see `journal.messages`."""
        _systemd("messages")
        return await journal.messages(unit and systemd.unit_name(unit), pattern, since, invocation)

    async def exposed_wait_message(
        self, unit: str | None, pattern: str, since: float | None, timeout: float
    ) -> str | None:
        """Wait up to *timeout* for a message; see `journal.wait_message`."""
        _systemd("wait_message")
        return await journal.wait_message(unit and systemd.unit_name(unit), pattern, since, timeout)

    async def exposed_relay(
        self, path: str, method: str, args: tuple[object, ...], kwargs: dict[str, object]
    ) -> object:
        """Call *method* on the arpyc service that listens on the guest's
        Unix socket *path*, and return its answer.

        A long-lived guest process serves the host this way, with no
        process started per call: 0.3-0.5 ms against 30-80 ms for a
        command (`vivarium.pytest_worker`)."""
        stream = await anyio.connect_unix(path)
        # arpyc reads a raw fd from the loop; the duplicate outlives the stream.
        fd = os.dup(stream.extra(SocketAttribute.raw_socket).fileno())
        await stream.aclose()
        conn = connect(fd)
        answer: object = None
        failed: Exception | None = None
        async with anyio.create_task_group() as group:
            await group.start(conn.serve_forever)
            try:
                answer = await conn.call(method, args, kwargs)
            except EOFError:
                # Not EOFError: the host reads that as this channel gone.
                failed = ConnectionError(f"{path} closed the connection before it answered {method}")
            except Exception as error:  # noqa: BLE001 -- raised below, outside the group
                # Raised in the group, it would leave wrapped in an ExceptionGroup.
                failed = error
            finally:
                conn.close()
        if failed is not None:
            raise failed
        return answer


UNIX_PREFIX = "unix:"
"""A :data:`TTY` that starts with this names a socket path instead.  A
container has no serial line: the agent listens on a socket in a
directory the host binds in, and the host connects once it sees
:data:`AGENT_READY`."""


PORT_PREFIX = "virtio-port:"
"""A :data:`TTY` that starts with this names a virtio-serial port. A guest
with no udev has no ``/dev/virtio-ports/<name>`` link, so the agent finds the
port by the name sysfs gives it, as udev's rule does."""

VIRTIO_PORTS = Path("/sys/class/virtio-ports")


def virtio_port(name: str, ports: Path = VIRTIO_PORTS) -> Path:
    """The device node of the virtio-serial port called *name*."""
    for port in sorted(ports.iterdir()):
        if (port / "name").read_text().strip() == name:
            return Path("/dev") / port.name
    raise FileNotFoundError(f"no virtio-serial port is named {name!r} in {ports}")


def _accept_one(path: str) -> int:
    Path(path).unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(1)
    # Listening before the ready line, so the host's connect never races
    # the bind.
    print(AGENT_READY, flush=True)
    conn, _ = server.accept()
    server.close()
    return conn.detach()


async def _serve() -> None:
    if TTY.startswith(UNIX_PREFIX):
        fd = await anyio.to_thread.run_sync(_accept_one, TTY[len(UNIX_PREFIX) :])
        conn = listen(fd, Agent(), raw_tty=False)
    else:
        device = virtio_port(TTY[len(PORT_PREFIX) :]) if TTY.startswith(PORT_PREFIX) else Path(TTY)
        fd = os.open(device, os.O_RDWR)
        # A krun guest's channel is a virtio-console port that is not a
        # console, so it has no line discipline to make raw.
        conn = listen(fd, Agent(), raw_tty=os.isatty(fd))
        print(AGENT_READY, flush=True)
    async with anyio.create_task_group() as group:
        # `vivarium.cloud`: the guest calls the host's cloud API through this channel.
        if os.environ.get("VIVARIUM_CLOUD") == "1":
            await group.start(cloud.serve, conn)
        await conn.serve_forever()
        group.cancel_scope.cancel()


def main() -> None:
    # The OOM killer takes something else first: a killed agent reads as a
    # hung guest. A container guest's user namespace refuses a negative
    # score, and the agent then runs at the default.
    with contextlib.suppress(PermissionError):
        OOM_SCORE_ADJ.write_text(str(OOM_PROTECTED))
    anyio.run(_serve)


if __name__ == "__main__":
    main()
