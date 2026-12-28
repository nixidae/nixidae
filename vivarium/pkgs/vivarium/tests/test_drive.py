"""What the driver does when things go wrong.

These need no guest, because the cases worth pinning are the ones a
working guest never reaches: a boot that fails partway, and a phase that
raises. Both are about whether the guests get stopped afterwards, and a
guest that is not stopped is a UML kernel spinning on a core until
somebody notices.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import anyio
import pytest
from vivarium import exports, places
from vivarium.control import RUN_FILE, SOCKET, Op, RunFile, request, watch
from vivarium.driver import drive
from vivarium.events import Event, Kind, Level
from vivarium.exits import Exit
from vivarium.monitor import LIVE
from vivarium.phases import Move, PhaseState, Stop, transition
from vivarium.session import Session
from vivarium.spec import PhaseSpec, SegmentSpec, Spec
from vivarium_runner import MachineError, Machines, RunContext
from vivarium_runner.roots import Roots
from vivarium_runner.testing import machine_json

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator

    from vivarium.sinks import Sink


class FakeSession(Session):
    """A session that boots nothing and records what was called.

    A `Session` subclass, so `drive` takes it as it takes the real one. Each
    method overridden here has the real method's signature.
    """

    def __init__(self, *, boot_error: Exception | None = None, out: Path | None = None) -> None:
        self.spec = Spec(machines=[], phases=[PhaseSpec(name="one", script=Path("x"))])
        self.state: dict[str, PhaseState] = {"one": PhaseState.PENDING}
        # Somewhere real: every drive serves its control socket there.
        self.out = out or Path(tempfile.mkdtemp(prefix="fake-session-"))
        self.vms: Machines | None = None
        self.errors: dict[str, str] = {}
        self.ran: list[str] = []
        self.boot_error = boot_error
        self.booted = False
        self.torn_down = False
        self.killed: bool | None = None
        self.wrote = False
        self.said: list[str] = []
        self.following: bool | None = None
        self.sink: Sink | None = None
        self.stopped: Stop | None = None
        self.written = False
        self.roots = Roots()

    def emit(self, kind: Kind, text: str, *, level: Level = Level.INFO, **data: object) -> None:
        self.said.append(f"{kind}:{text}")
        if self.sink is not None:
            self.sink.emit(Event(at=0.0, kind=kind, level=level, text=text, data=dict(data)))

    def replay(self, lines: int = 20, nodes: Collection[str] | None = None) -> None:
        self.said.append("replay")

    @contextlib.contextmanager
    def _capture(self, phase: str | None = None, copy: io.StringIO | None = None) -> Iterator[None]:
        if copy is None:
            yield
        else:
            with contextlib.redirect_stdout(copy):
                yield

    async def ensure(self, names: Collection[str]) -> None:
        pass

    async def boot(self, only: Collection[str] | None = None) -> Machines:
        self.booted = True
        if self.boot_error is not None:
            raise self.boot_error
        return Machines()

    def pending(self) -> list[PhaseSpec]:
        return [phase for phase in self.spec.phases if self.state[phase.name] is PhaseState.PENDING]

    async def run(self, phase: PhaseSpec) -> PhaseState:
        transition(self.state[phase.name], Move.START)
        self.ran.append(phase.name)
        self.state[phase.name] = PhaseState.PASSED
        return PhaseState.PASSED

    def write_output(self) -> None:
        self.wrote = True
        self.said.append("write")
        states = {name: str(state) for name, state in self.state.items()}
        stopped = None if self.stopped is None else self.stopped.reason
        passed = stopped is None and all(state == "passed" for state in states.values())
        self.emit(Kind.RUN_FINISHED, "verdict", passed=passed, states=states, stopped=stopped)

    def write_report(self) -> None:
        self.said.append("report")

    async def teardown(self, *, kill: bool = False) -> None:
        self.torn_down = True
        self.killed = kill
        self.said.append("teardown")

    async def drain(self) -> None:
        self.said.append("drain")

    async def follow(self, interval: float = 0.25) -> None:
        self.following = True
        try:
            await anyio.sleep_forever()
        finally:
            self.following = False


@pytest.mark.anyio
class TestTeardownAlwaysHappens:
    async def test_a_good_run_tears_down(self) -> None:
        session = FakeSession()
        await drive(session)
        assert session.torn_down

    async def test_a_failed_boot_still_tears_down(self) -> None:
        """The one that leaked.

        `boot` lets every guest settle before it reports, so a failure
        can leave others running. With the boot outside the `try` nothing
        ever stopped them, and the process exited leaving kernels behind.
        """
        session = FakeSession(boot_error=MachineError("no"))
        await drive(session)
        assert session.torn_down, "a failed boot left the guests running"

    async def test_a_failed_boot_is_not_a_traceback(self) -> None:
        session = FakeSession(boot_error=MachineError("no"))
        await drive(session)
        assert session.state["one"] is PhaseState.PENDING

    async def test_the_evidence_is_written_even_when_the_boot_failed(self) -> None:
        """A run that got nowhere is still a run somebody has to read."""
        session = FakeSession(boot_error=MachineError("no"))
        await drive(session)
        assert session.wrote

    async def test_a_failed_boot_replays_the_consoles(self) -> None:
        """The only thing that says *why* it would not boot.

        A guest that never answers cannot be asked anything, so its last
        console lines are the whole of the evidence.
        """
        session = FakeSession(boot_error=MachineError("no"))
        await drive(session)
        assert "replay" in session.said


@pytest.mark.anyio
class TestTheJournalFollower:
    async def test_it_stops_when_the_drive_ends(self) -> None:
        """`follow` never returns by itself, so a drive that forgot to
        cancel it would never return either."""
        session = FakeSession()
        with anyio.fail_after(5):
            await drive(session)
        assert session.following is False

    async def test_it_stops_when_the_boot_failed(self) -> None:
        session = FakeSession(boot_error=MachineError("no"))
        with anyio.fail_after(5):
            await drive(session)
        assert session.following is False

    async def test_the_last_entries_come_before_the_verdict(self) -> None:
        """A reader of `events.jsonl` stops at `run_finished`. A guest's
        last words after it are words nobody reads."""
        session = FakeSession()
        await drive(session)
        assert session.said.index("drain") < session.said.index("write")

    async def test_the_report_is_written_after_the_teardown(self) -> None:
        """The verdict comes first, so a watcher does not wait for the
        guests to go down; the report after, so it holds the teardown."""
        session = FakeSession()
        await drive(session)
        assert session.said.index("write") < session.said.index("teardown") < session.said.index("report")

    async def test_a_run_nobody_can_reach_kills_its_guests(self) -> None:
        session = FakeSession()
        await drive(session, control=False)
        assert session.killed is True

    async def test_a_run_with_a_socket_powers_its_guests_off(self) -> None:
        session = FakeSession()
        await drive(session)
        assert session.killed is False


async def until_paused(socket: Path) -> None:
    with anyio.fail_after(5):
        while True:
            # The file exists from bind(), a moment before listen(): a
            # connect in between is refused. Measured on a loaded host.
            with contextlib.suppress(ConnectionRefusedError):
                if socket.exists() and (await request(socket, Op.STATE)).result == "paused":
                    return
            await anyio.sleep(0.01)


@pytest.mark.anyio
class TestBreakpoints:
    async def test_a_break_pauses_before_the_phase_until_continue(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            assert session.ran == [], "the phase ran through its breakpoint"
            reply = await request(socket, Op.EXEC, "21 * 2")
            assert reply.result == "42"
            assert (await request(socket, Op.CONTINUE)).ok
        assert session.ran == ["one"]
        assert session.torn_down
        assert not socket.exists(), "the socket outlived the run"

    async def test_a_phase_run_while_paused_is_not_run_again(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            reply = await request(socket, Op.RUN, "one")
            assert reply.result == "passed"
            await request(socket, Op.CONTINUE)
        assert session.ran == ["one"]

    async def test_ctl_run_refuses_a_running_phase(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            session.state["one"] = PhaseState.RUNNING
            reply = await request(socket, Op.RUN, "one")
            assert reply.refused
            assert reply.error == "one: a running phase cannot start"
            assert session.ran == []
            session.state["one"] = PhaseState.PENDING
            await request(socket, Op.CONTINUE)
        assert session.ran == ["one"]

    async def test_env_hands_over_what_the_phases_exported(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            assert exports.decode((await request(socket, Op.ENV)).result or "") == {}
            sink = exports.Exports()
            session.vms = Machines(context=RunContext(artifacts=tmp_path, access=tmp_path, exports=sink))
            await session.vms.export("KUBECONFIG", "/k")
            reply = await request(socket, Op.ENV)
            assert reply.ok
            assert exports.decode(reply.result or "") == {"KUBECONFIG": "/k"}
            session.vms = None
            await request(socket, Op.CONTINUE)

    async def test_a_failure_pauses_with_the_state_intact(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = FakeSession(out=tmp_path)

        async def fail(phase: PhaseSpec) -> PhaseState:
            session.state[phase.name] = PhaseState.FAILED
            return PhaseState.FAILED

        monkeypatch.setattr(session, "run", fail)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, break_on_failure=True))
            await until_paused(socket)
            reply = await request(socket, Op.STATE)
            assert reply.state == {"one": "failed"}
            assert not session.torn_down, "the guests went down before anyone looked"
            await request(socket, Op.CONTINUE)
        assert session.torn_down

    async def test_exec_while_running_and_nothing_that_needs_a_pause(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`exec` runs beside a phase. `run`, `pytest` and `continue` are
        the scheduler's business, and wait for a pause."""
        session = FakeSession(out=tmp_path)
        started = anyio.Event()
        release = anyio.Event()

        async def slow(phase: PhaseSpec) -> PhaseState:
            started.set()
            await release.wait()
            session.state[phase.name] = PhaseState.PASSED
            return PhaseState.PASSED

        monkeypatch.setattr(session, "run", slow)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, break_on_failure=True))
            await started.wait()
            reply = await request(socket, Op.EXEC, "print('beside'); 1")
            assert reply.ok, reply.error
            assert (reply.output, reply.result) == ("beside\n", "1")
            chunks: list[str] = []
            code = "print('one'); await anyio.sleep(0); print('two')"
            streamed = await request(socket, Op.EXEC, code, chunk=chunks.append)
            assert streamed.ok, streamed.error
            assert "".join(chunks) == streamed.output == "one\ntwo\n"
            assert len(chunks) > 1, "the output came in one piece, not as it was printed"
            for op, arg in ((Op.RUN, "one"), (Op.PYTEST, str(tmp_path)), (Op.CONTINUE, "")):
                reply = await request(socket, op, arg)
                assert reply.status is Exit.REFUSED
                assert "only while paused" in (reply.error or "")
            release.set()

    async def test_a_deep_output_directory_still_pauses(self, tmp_path: Path) -> None:
        """`<out>/control.sock` is longer than `sun_path` under a deep `--out`.

        Measured: a scratch directory of 95 characters failed the drive with
        `OSError: AF_UNIX path too long`, and no breakpoint was reachable.
        """
        deep = tmp_path / ("d" * 60) / ("e" * 60)
        deep.mkdir(parents=True)
        session = FakeSession(out=deep)
        assert len(str(deep / SOCKET)) > 108
        socket = places.socket(deep, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            assert (await request(socket, Op.CONTINUE)).ok
        assert session.ran == ["one"]

    async def test_reload_runs_the_new_phases_on_the_same_guests(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = FakeSession(out=tmp_path)
        ran: list[tuple[str, Path | None]] = []

        async def record(phase: PhaseSpec) -> PhaseState:
            ran.append((phase.name, phase.script))
            session.state[phase.name] = PhaseState.PASSED
            return PhaseState.PASSED

        monkeypatch.setattr(session, "run", record)
        new = Spec(
            machines=[],
            phases=[PhaseSpec(name="one", script=Path("v2")), PhaseSpec(name="two", script=Path("t"), after=["one"])],
        )
        spec = tmp_path / "spec.json"
        spec.write_text(new.model_dump_json())
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"], spec=Path("old.json")))
            await until_paused(socket)
            reply = await request(socket, Op.RELOAD, str(spec))
            assert reply.ok, reply.error
            assert reply.result == "added two; changed one"
            about = RunFile.from_json((tmp_path / RUN_FILE).read_text())
            assert about.test is not None
            assert (about.test.phases, about.test.spec) == (("one", "two"), spec)
            assert (await request(socket, Op.CONTINUE)).ok
        assert ran == [("one", Path("v2")), ("two", Path("t"))]

    async def test_reload_refuses_changed_guests_and_waits_for_a_pause(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        spec = tmp_path / "spec.json"
        spec.write_text(Spec(machines=[machine_json("new")], phases=session.spec.phases).model_dump_json())
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            reply = await request(socket, Op.RELOAD, str(spec))
            assert reply.status is Exit.REFUSED
            assert "the guests changed" in (reply.error or "")
            assert session.spec.machines == []
            assert (await request(socket, Op.CONTINUE)).ok
        assert session.ran == ["one"]

    async def test_reload_refuses_changed_segments(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        spec = tmp_path / "spec.json"
        changed = Spec(machines=[], segments={"core": SegmentSpec(hub=True)}, phases=session.spec.phases)
        spec.write_text(changed.model_dump_json())
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            reply = await request(socket, Op.RELOAD, str(spec))
            assert reply.status is Exit.REFUSED
            assert "the segments changed" in (reply.error or "")
            assert session.spec.segments == {}
            assert (await request(socket, Op.CONTINUE)).ok

    async def test_reload_refuses_changed_templates(self, tmp_path: Path) -> None:
        """nixidae/nixidae#1612: the run kept launching the old template."""
        session = FakeSession(out=tmp_path)
        spec = tmp_path / "spec.json"
        changed = Spec(machines=[], templates=[machine_json("worker")], phases=session.spec.phases)
        spec.write_text(changed.model_dump_json())
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            reply = await request(socket, Op.RELOAD, str(spec))
            assert reply.status is Exit.REFUSED
            assert "the templates changed" in (reply.error or "")
            assert session.spec.templates == []
            assert (await request(socket, Op.CONTINUE)).ok

    async def _watched(self, session: FakeSession, socket: Path, op: Op) -> list[str]:
        """The `event` of each item `watch` streams across a pause that `op` ends."""
        seen: list[str] = []
        live = anyio.Event()

        async def follow() -> None:
            async for item in watch(socket):
                if item == LIVE:
                    live.set()
                seen.append(item["event"])

        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"]))
            await until_paused(socket)
            group.start_soon(follow)
            with anyio.fail_after(5):
                await live.wait()
                assert (await request(socket, op)).ok
        return seen

    async def test_watch_streams_the_pause_and_then_the_verdict(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        seen = await self._watched(session, places.socket(tmp_path, SOCKET), Op.CONTINUE)
        assert seen == ["paused", "live", "resumed", "finished"]

    async def test_a_watcher_of_a_stopped_run_gets_its_verdict(self, tmp_path: Path) -> None:
        """`stop` cancels the phases, not the socket: the verdict reaches
        each watcher before the run closes it."""
        session = FakeSession(out=tmp_path)
        seen = await self._watched(session, places.socket(tmp_path, SOCKET), Op.STOP)
        assert seen == ["paused", "live", "finished"]
        assert session.stopped is not None
        assert session.torn_down

    @pytest.mark.parametrize("control", [True, False])
    async def test_a_socket_without_a_breakpoint_unless_turned_off(
        self, tmp_path: Path, control: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = FakeSession(out=tmp_path)
        seen: list[bool] = []

        async def look(phase: PhaseSpec) -> PhaseState:
            seen.append((places.socket(tmp_path, SOCKET)).exists())
            session.state[phase.name] = PhaseState.PASSED
            return PhaseState.PASSED

        monkeypatch.setattr(session, "run", look)
        await drive(session, control=control)
        assert seen == [control]
        assert not (places.socket(tmp_path, SOCKET)).exists()


@pytest.mark.anyio
class TestLimit:
    async def _hangs(self, phase: PhaseSpec) -> PhaseState:
        await anyio.sleep_forever()
        raise AssertionError(phase)

    async def test_a_run_past_its_limit_stops_and_tears_down(self, monkeypatch: pytest.MonkeyPatch) -> None:
        session = FakeSession()
        monkeypatch.setattr(session, "run", self._hangs)
        with anyio.fail_after(10):
            await drive(session, timeout=0.05)
        assert session.stopped == Stop.by_limit(0.05)
        assert session.torn_down
        assert session.wrote

    async def test_a_run_inside_its_limit_passes(self) -> None:
        session = FakeSession()
        await drive(session, timeout=60)
        assert session.stopped is None
        assert session.ran == ["one"]

    async def test_a_slow_teardown_after_the_last_phase_is_no_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        session = FakeSession()

        async def slow(*, kill: bool = False) -> None:
            await anyio.sleep(0.4)
            session.torn_down = True

        monkeypatch.setattr(session, "teardown", slow)
        await drive(session, timeout=0.2)
        assert session.torn_down
        assert session.stopped is None

    async def test_a_pause_does_not_count(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"], timeout=0.5))
            await until_state(socket, "paused")
            await anyio.sleep(0.8)
            assert (await request(socket, Op.STATE)).result == "paused"
            assert (await request(socket, Op.CONTINUE)).ok
        assert session.stopped is None
        assert session.ran == ["one"]


async def until_state(socket: Path, result: str) -> None:
    with anyio.fail_after(5):
        while True:
            with contextlib.suppress(ConnectionRefusedError, FileNotFoundError):
                if (await request(socket, Op.STATE)).result == result:
                    return
            await anyio.sleep(0.01)


@pytest.mark.anyio
class TestHold:
    async def test_ready_holds_the_guests_until_stop_and_then_passes(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        socket = places.socket(tmp_path, SOCKET)
        seen: list[str] = []

        async def follow() -> None:
            async for item in watch(socket):
                seen.append(item["event"])

        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, hold=True, break_on_failure=True))
            await until_state(socket, "ready")
            assert session.ran == ["one"]
            assert not session.torn_down, "the environment went down at ready"
            (tmp_path / "access").mkdir(exist_ok=True)
            (tmp_path / "access" / "kubeconfig").write_text("an admin key")
            group.start_soon(follow)
            assert (await request(socket, Op.STOP)).ok
        assert session.torn_down
        assert session.stopped is None, "a stop at ready is the end of the run, not an interruption"
        assert seen == ["ready", "live", "resumed", "finished"]
        assert list((tmp_path / "access").iterdir()) == [], "a key outlived the guests it opens"
        assert "ready:ready; the guests stay up until the run is stopped" in session.said

    async def test_continue_at_ready_runs_what_reload_added_and_holds_again(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        new = Spec(
            machines=[],
            phases=[PhaseSpec(name="one", script=Path("x")), PhaseSpec(name="two", script=Path("t"), after=["one"])],
        )
        spec = tmp_path / "spec.json"
        spec.write_text(new.model_dump_json())
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, hold=True, break_on_failure=True))
            await until_state(socket, "ready")
            assert (await request(socket, Op.RELOAD, str(spec))).ok
            assert (await request(socket, Op.CONTINUE)).ok
            # The reply comes before the resume: wait for the new phase, then for ready.
            with anyio.fail_after(5):
                while session.ran != ["one", "two"]:
                    await anyio.sleep(0.01)
            await until_state(socket, "ready")
            assert not session.torn_down, "continue at ready ended the environment"
            assert (await request(socket, Op.STOP)).ok
        assert session.torn_down
        assert session.stopped is None

    async def test_a_failure_pauses_and_never_reads_ready(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = FakeSession(out=tmp_path)

        async def fail(phase: PhaseSpec) -> PhaseState:
            session.state[phase.name] = PhaseState.FAILED
            return PhaseState.FAILED

        monkeypatch.setattr(session, "run", fail)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, hold=True, break_on_failure=True))
            await until_state(socket, "paused")
            assert (await request(socket, Op.CONTINUE)).ok
        assert session.torn_down
        assert not any(said.startswith("ready:") for said in session.said)

    async def test_a_stop_before_ready_is_still_a_stop(self, tmp_path: Path) -> None:
        session = FakeSession(out=tmp_path)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["one"], hold=True))
            await until_state(socket, "paused")
            assert (await request(socket, Op.STOP)).ok
        assert session.stopped is not None
        assert session.ran == []


def parallel_session(**phases: list[str]) -> FakeSession:
    """Phases on guests `a` and `b`, each on the guests named, all after `boot`."""
    session = FakeSession()
    session.spec = Spec(
        machines=[machine_json("a"), machine_json("b")],
        phases=[
            PhaseSpec(name="boot", script=Path("x")),
            *(PhaseSpec(name=name, script=Path("x"), nodes=nodes, after=["boot"]) for name, nodes in phases.items()),
            PhaseSpec(name="end", script=Path("x"), after=list(phases)),
        ],
    )
    session.state = {phase.name: PhaseState.PENDING for phase in session.spec.phases}
    return session


class Overlap:
    """A `run` that records how many phases were running at once."""

    def __init__(self, session: FakeSession, fail: str | None = None) -> None:
        self.session = session
        self.fail = fail
        self.now: set[str] = set()
        self.most = 0
        self.seen_beside: dict[str, set[str]] = {}

    async def __call__(self, phase: PhaseSpec) -> PhaseState:
        self.now.add(phase.name)
        self.most = max(self.most, len(self.now))
        self.seen_beside[phase.name] = set(self.now) - {phase.name}
        await anyio.sleep(0 if phase.name == self.fail else 0.05)
        self.seen_beside[phase.name] |= self.now - {phase.name}
        self.now.discard(phase.name)
        self.session.ran.append(phase.name)
        state = PhaseState.FAILED if phase.name == self.fail else PhaseState.PASSED
        self.session.state[phase.name] = state
        return state


@pytest.mark.anyio
class TestPhasesAtOnce:
    async def test_disjoint_guests_run_together(self, monkeypatch: pytest.MonkeyPatch) -> None:
        session = parallel_session(left=["a"], right=["b"])
        run = Overlap(session)
        monkeypatch.setattr(session, "run", run)
        with anyio.fail_after(5):
            await drive(session)
        assert run.seen_beside["left"] == {"right"}
        assert run.most == 2

    async def test_a_dependent_waits_for_every_dependency(self, monkeypatch: pytest.MonkeyPatch) -> None:
        session = parallel_session(left=["a"], right=["b"])
        run = Overlap(session)
        monkeypatch.setattr(session, "run", run)
        await drive(session)
        assert session.ran[-1] == "end"
        assert run.seen_beside["end"] == set()

    async def test_phases_that_declare_nothing_run_one_at_a_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Every session written before `nodes` existed."""
        session = parallel_session(left=[], right=[])
        run = Overlap(session)
        monkeypatch.setattr(session, "run", run)
        await drive(session)
        assert run.most == 1

    async def test_a_shared_guest_is_a_queue(self, monkeypatch: pytest.MonkeyPatch) -> None:
        session = parallel_session(left=["a"], right=["a", "b"])
        run = Overlap(session)
        monkeypatch.setattr(session, "run", run)
        await drive(session)
        assert run.most == 1

    async def test_serial_runs_one_at_a_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        session = parallel_session(left=["a"], right=["b"])
        run = Overlap(session)
        monkeypatch.setattr(session, "run", run)
        await drive(session, serial=True)
        assert run.most == 1
        assert session.ran == ["boot", "left", "right", "end"], "not the order Nix sorted"

    async def test_a_failure_pauses_only_once_the_others_have_ended(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Paused means nothing is running. `exec` against a guest a phase
        is still driving is the race breakpoints exist to avoid."""
        session = parallel_session(left=["a"], right=["b"])
        session.out = tmp_path
        run = Overlap(session, fail="left")
        monkeypatch.setattr(session, "run", run)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, break_on_failure=True))
            await until_paused(socket)
            reply = await request(socket, Op.STATE)
            assert reply.state is not None
            assert reply.state["left"] == "failed"
            assert reply.state["right"] == "passed", "paused while `right` still ran"
            assert (await request(socket, Op.CONTINUE)).ok

    async def test_a_breakpoint_holds_back_only_its_phase(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = parallel_session(left=["a"], right=["b"])
        session.out = tmp_path
        run = Overlap(session)
        monkeypatch.setattr(session, "run", run)
        socket = places.socket(tmp_path, SOCKET)
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: drive(session, breaks=["end"]))
            await until_paused(socket)
            assert "end" not in session.ran
            assert {"left", "right"} <= set(session.ran)
            await request(socket, Op.CONTINUE)
        assert session.ran[-1] == "end"


@pytest.mark.anyio
class TestPendingIsAskedAgain:
    async def test_a_phase_marked_done_mid_loop_is_not_run(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The bug the guest test found.

        A list of phases taken once before the loop still holds a phase
        that a failure skipped while the loop was running. Asking again
        each time is what makes the skip mean anything.
        """
        session = FakeSession()
        session.spec = Spec(
            machines=[],
            phases=[
                PhaseSpec(name="a", script=Path("x")),
                PhaseSpec(name="b", script=Path("y"), after=["a"]),
            ],
        )
        session.state = {"a": PhaseState.PENDING, "b": PhaseState.PENDING}
        ran: list[str] = []

        async def run(phase: PhaseSpec) -> PhaseState:
            ran.append(phase.name)
            session.state[phase.name] = PhaseState.FAILED
            # What `Session.run` does on a failure.
            session.state["b"] = PhaseState.SKIPPED
            return PhaseState.FAILED

        monkeypatch.setattr(session, "run", run)
        await drive(session)
        assert ran == ["a"], f"ran a phase that was skipped mid-loop: {ran}"
