"""The D-Bus client against a manager made of jeepney: a build sandbox has no
systemd. Every guest test runs it against the real one."""

from __future__ import annotations

import signal
import tempfile
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
from anyio.abc import SocketStream
from jeepney.low_level import HeaderFields, Message, Parser
from jeepney.wrappers import DBusAddress, new_error, new_method_return, new_signal
from vivarium_agent import systemd
from vivarium_agent.channel import Verb

UNIT_PATH = "/org/freedesktop/systemd1/unit/web_2eservice"


@pytest.mark.parametrize(
    ("given", "unit"),
    [
        ("web", "web.service"),
        ("web.service", "web.service"),
        ("multi-user.target", "multi-user.target"),
        ("getty@tty1", "getty@tty1.service"),
        ("dhcpcd.conf", "dhcpcd.conf.service"),
        ("web*", "web*"),
        ("/", "-.mount"),
        ("/nix/.ro-store", "nix-.ro\\x2dstore.mount"),
        ("//var//lib/", "var-lib.mount"),
        ("/.hidden", "\\x2ehidden.mount"),
        ("/dev/disk/by-label/å", "dev-disk-by\\x2dlabel-\\xc3\\xa5.device"),
    ],
)
def test_a_name_is_the_unit_systemctl_takes_it_for(given: str, unit: str) -> None:
    assert systemd.unit_name(given) == unit


MAIN_PID = 428
JOB_PATH = "/org/freedesktop/systemd1/job/7"
JOBS = {*(verb.value for verb in Verb), "StartTransientUnit"}
MANAGER = DBusAddress("/org/freedesktop/systemd1", interface="org.freedesktop.systemd1.Manager")


class FakeManager:
    """Answers `LoadUnit`, `Get`, `ListUnitsByPatterns` and the job methods; `say` changes the state with a signal."""

    def __init__(self, state: str) -> None:
        self.state = state
        self.asked: list[str] = []
        self.jobs: list[tuple[object, ...]] = []
        self.connections = 0
        self.queued: list[tuple[int, str, str, str, str, str]] = []
        """What `ListJobs` answers."""
        self.result = "done"
        """How each job ends, which systemd says before it answers the call that queued it."""
        self._streams: list[SocketStream] = []
        self._serial = 1000

    async def say(self, state: str) -> None:
        self.state = state
        self._serial += 1
        emitter = DBusAddress(UNIT_PATH, interface="org.freedesktop.DBus.Properties")
        for stream in self._streams:
            await stream.send(new_signal(emitter, "PropertiesChanged", "s", ("Unit",)).serialise(self._serial))

    async def drop(self) -> None:
        """Close every connection, as `daemon-reexec` does."""
        for stream in self._streams:
            await stream.aclose()
        self._streams.clear()

    def _answer(self, call: Message) -> Message:
        member = call.header.fields[HeaderFields.member]
        self.asked.append(member)
        rows = [("web.service", "The web", "loaded", "failed", "failed", "", UNIT_PATH, 0, "", "/")]
        answer: Message
        if (
            member in {"LoadUnit", "StartUnit", "StopUnit", "RestartUnit", "ReloadUnit", "KillUnit"}
            and " " in call.body[0]
        ):
            answer = new_error(call, "org.freedesktop.systemd1.BadName", "s", ("no such name",))
        elif member == "LoadUnit":
            answer = new_method_return(call, "o", (UNIT_PATH,))
        elif member == "Get" and call.body == ("org.freedesktop.systemd1.Service", "MainPID"):
            answer = new_method_return(call, "v", (("u", MAIN_PID),))
        elif member == "Get":
            answer = new_method_return(call, "v", (("s", self.state),))
        elif member in {"StartUnit", "StopUnit", "RestartUnit", "ReloadUnit"} or member == "StartTransientUnit":
            self.jobs.append((member, *call.body))
            answer = new_method_return(call, "o", (JOB_PATH,))
        elif member == "KillUnit":
            self.jobs.append((member, *call.body))
            answer = new_method_return(call)
        elif member == "ListJobs":
            answer = new_method_return(call, "a(usssoo)", (self.queued,))
        elif member == "Reload":
            self.jobs.append((member,))
            answer = new_method_return(call)
        else:
            answer = new_method_return(call, "a(ssssssouso)", (rows,))
        return answer

    async def serve(self, stream: SocketStream) -> None:
        self.connections += 1
        # The login and `BEGIN` come in one piece.
        login = await stream.receive()
        assert login.startswith(b"\0AUTH EXTERNAL ")
        assert login.endswith(b"BEGIN\r\n")
        # A signal right behind the answer, in one piece, as a booting systemd sends it.
        self._serial += 1
        signal = new_signal(DBusAddress(UNIT_PATH, interface="x.y"), "PropertiesChanged").serialise(self._serial)
        await stream.send(b"OK 0123456789abcdef0123456789abcdef\r\n" + signal)
        self._streams.append(stream)
        parser = Parser()
        try:
            while True:
                for call in parser.feed(await stream.receive()):
                    answer = self._answer(call)
                    if call.header.fields[HeaderFields.member] in JOBS:
                        self._serial += 1
                        ended = new_signal(MANAGER, "JobRemoved", "uoss", (7, JOB_PATH, "web.service", self.result))
                        await stream.send(ended.serialise(self._serial))
                    self._serial += 1
                    await stream.send(answer.serialise(self._serial))
        except (anyio.EndOfStream, anyio.ClosedResourceError, anyio.BrokenResourceError):
            if stream in self._streams:
                self._streams.remove(stream)


@asynccontextmanager
async def manager(state: str) -> AsyncGenerator[tuple[FakeManager, Path]]:
    fake = FakeManager(state)
    # Not `tmp_path`: a socket's path is at most 107 bytes.
    with tempfile.TemporaryDirectory() as folder:
        socket = Path(folder) / "private"
        async with await anyio.create_unix_listener(socket) as listener, anyio.create_task_group() as group:
            group.start_soon(listener.serve, fake.serve, None)
            yield fake, socket
            group.cancel_scope.cancel()


def run(state: str, body: Callable[[FakeManager, Path], Awaitable[None]]) -> None:
    async def main() -> None:
        with anyio.fail_after(10):
            async with manager(state) as (fake, socket):
                await body(fake, socket)

    anyio.run(main)


def test_a_wait_ends_with_the_signal_and_asks_nothing_between() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        found: list[str] = []

        async def wait() -> None:
            found.append(await systemd.wait_unit("web", 5, socket))

        async with anyio.create_task_group() as group:
            group.start_soon(wait)
            await anyio.wait_all_tasks_blocked()
            while fake.asked.count("Get") < 1:
                await anyio.lowlevel.checkpoint()
            await anyio.sleep(0.2)
            # The signal behind the login makes one read more.
            assert fake.asked == ["LoadUnit", "Get"] * 2
            await fake.say("activating")
            await fake.say("active")
        assert found == ["active"]

    run("inactive", body)


def test_a_wait_for_the_end_takes_an_active_unit_for_not_yet() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        ended = (systemd.ActiveState.INACTIVE, systemd.ActiveState.FAILED)
        found: list[str] = []

        async def wait() -> None:
            found.append(await systemd.wait_unit("web", 5, socket, ended))

        async with anyio.create_task_group() as group:
            group.start_soon(wait)
            while fake.asked.count("Get") < 1:
                await anyio.lowlevel.checkpoint()
            await fake.say("inactive")
        assert found == ["inactive"]

    run("active", body)


def test_a_failed_unit_ends_the_wait() -> None:
    async def body(_: FakeManager, socket: Path) -> None:
        assert await systemd.wait_unit("web", 5, socket) == "failed"

    run("failed", body)


def test_a_wait_past_its_timeout_says_the_last_state() -> None:
    async def body(_: FakeManager, socket: Path) -> None:
        assert await systemd.wait_unit("web", 0.3, socket) == "activating"

    run("activating", body)


def test_a_wait_outlives_a_daemon_reexec() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        found: list[str] = []

        async def wait() -> None:
            found.append(await systemd.wait_unit("web", 5, socket))

        async with anyio.create_task_group() as group:
            group.start_soon(wait)
            while fake.asked.count("Get") < 1:
                await anyio.lowlevel.checkpoint()
            await fake.drop()
            fake.state = "active"
        assert (found, fake.connections) == (["active"], 2)

    run("inactive", body)


def test_a_name_systemd_refuses_is_unknown() -> None:
    async def body(_: FakeManager, socket: Path) -> None:
        assert await systemd.unit_state("bad name", socket) == "unknown"
        assert await systemd.wait_unit("bad name", 5, socket) == "unknown"

    run("active", body)


def test_a_job_is_queued_with_the_unit_systemctl_names_and_replace() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        for verb in Verb:
            assert await systemd.queue(verb, "web", socket) == JOB_PATH
        assert fake.jobs == [(verb.value, "web.service", "replace") for verb in Verb]

    run("active", body)


def test_a_job_that_ends_before_its_answer_is_not_missed() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        assert await systemd.finish(Verb.STOP, "web", 5, socket) == "done"
        fake.result = "failed"
        assert await systemd.finish(Verb.START, "web", 5, socket) == "failed"

    run("active", body)


def test_a_transient_unit_carries_its_program_and_settings() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        properties = systemd.transient("/bin/x", ["x", "a b"], {"PATH": "/bin"}, "/srv", "tester", "/tmp/out")
        assert await systemd.run("probe", properties, 5, socket) == "done"
        [(member, name, mode, sent, aux)] = fake.jobs
        assert (member, name, mode, aux) == ("StartTransientUnit", "probe.service", "fail", [])
        assert isinstance(sent, list)
        assert {key: value for key, (_, value) in sent} == {
            "Description": "x a b",
            "Type": "exec",
            "ExecStart": [("/bin/x", ["x", "a b"], False)],
            "Environment": ["PATH=/bin"],
            "CollectMode": "inactive-or-failed",
            "WorkingDirectory": "/srv",
            "User": "tester",
            "StandardOutputFileToAppend": "/tmp/out",
            "StandardErrorFileToAppend": "/tmp/out",
        }

    run("active", body)


def test_a_kill_signals_every_process_of_the_unit() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        await systemd.kill("web", signal.SIGKILL, socket)
        assert fake.jobs == [("KillUnit", "web.service", "all", 9)]

    run("active", body)


def test_a_daemon_reload_calls_reload() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        await systemd.reload(socket)
        assert fake.jobs == [("Reload",)]

    run("active", body)


def test_main_pid_reads_the_service_property() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        assert await systemd.main_pid("web", socket) == MAIN_PID
        assert fake.asked == ["LoadUnit", "Get"]

    run("active", body)


def test_a_wait_for_no_jobs_ends_with_the_last_one() -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        fake.queued = [(7, "web.service", "start", "waiting", JOB_PATH, UNIT_PATH)]
        assert await systemd.wait_no_jobs(0.2, socket) == ("web.service",)
        left: list[tuple[str, ...]] = []

        async def wait() -> None:
            left.append(await systemd.wait_no_jobs(5, socket))

        async with anyio.create_task_group() as group:
            group.start_soon(wait)
            await anyio.wait_all_tasks_blocked()
            assert left == []
            fake.queued = []
            await fake.say("active")
        assert left == [()]

    run("inactive", body)


def test_a_job_on_a_name_systemd_refuses_raises() -> None:
    async def body(_: FakeManager, socket: Path) -> None:
        with pytest.raises(systemd.ManagerError, match="no such name"):
            await systemd.queue(Verb.RESTART, "bad name", socket)

    run("active", body)


@pytest.mark.parametrize(
    ("states", "starting"),
    [
        # A job that waits its turn is not what the boot waits for.
        ({"kubelet.service": "waiting", "load.service": "running"}, ("load.service",)),
        # Nothing runs, as with a job that waits for a device.
        ({"data.mount": "waiting", "app.service": "waiting"}, ("app.service", "data.mount")),
    ],
)
def test_a_boot_that_does_not_end_names_what_still_starts(states: dict[str, str], starting: tuple[str, ...]) -> None:
    async def body(fake: FakeManager, socket: Path) -> None:
        fake.queued = [
            (number, unit, "start", state, JOB_PATH, UNIT_PATH) for number, (unit, state) in enumerate(states.items())
        ]
        report = await systemd.system_state(0.2, socket)
        assert (report["state"], report["starting"]) == ("starting", starting)

    run("starting", body)


def test_a_degraded_boot_names_what_failed() -> None:
    async def body(_: FakeManager, socket: Path) -> None:
        assert await systemd.system_state(5, socket) == {
            "state": "degraded",
            "failed": ("web.service",),
            "starting": (),
        }
        [unit] = await systemd.list_units("*", socket=socket)
        assert unit == {
            "name": "web.service",
            "load": "loaded",
            "active": "failed",
            "sub": "failed",
            "description": "The web",
        }

    run("degraded", body)
