"""The run's clock, and the watchdog's thread. nixidae/nixidae#2360."""

from __future__ import annotations

import math
import threading
from pathlib import Path

import anyio
import pytest
from vivarium.exits import Exit
from vivarium.limit import Clock, RunLimit
from vivarium.phases import PhaseState, Stop, Verdict
from vivarium.session import Session
from vivarium.spec import PhaseSpec, Spec


class TestClock:
    def test_a_stopped_clock_never_ends(self) -> None:
        assert Clock(10).left(1000) == math.inf

    def test_only_running_time_counts(self) -> None:
        clock = Clock(10)
        clock.start(0)
        clock.stop(4)
        clock.start(100)
        assert clock.left(103) == 3

    def test_starting_twice_keeps_the_first_start(self) -> None:
        clock = Clock(10)
        clock.start(0)
        clock.start(5)
        assert clock.left(6) == 4


@pytest.mark.anyio
class TestWatchdog:
    async def test_it_acts_on_a_blocked_loop(self) -> None:
        hung = threading.Event()
        with RunLimit(0.05, hung.set, grace=0.05).running():
            # On the loop, as a phase that blocks it.
            assert hung.wait(10)

    async def test_a_run_that_closes_is_left_alone(self) -> None:
        hung = threading.Event()
        with RunLimit(0.05, hung.set, grace=0.05).running():
            pass
        assert not hung.wait(0.3)

    async def test_a_pause_holds_it(self) -> None:
        hung = threading.Event()
        limit = RunLimit(0.05, hung.set, grace=0.05)
        with limit.running():
            with limit.held():
                assert not hung.wait(0.3)
            assert hung.wait(10)

    async def test_the_teardown_has_the_grace_only(self) -> None:
        hung = threading.Event()
        limit = RunLimit(3600, hung.set, grace=0.05)
        with limit.running():
            limit.finish()
            assert hung.wait(10)

    async def test_no_limit_expires_after_the_last_phase(self) -> None:
        limit = RunLimit(0.05, lambda: None, grace=60)
        with limit.running():
            limit.finish()
            with anyio.move_on_after(0.2) as waited:
                await limit.expired()
        assert waited.cancelled_caught


class TestVerdictOfAHungRun:
    def session(self, out: Path, state: PhaseState) -> Session:
        session = Session(Spec(machines=[], phases=[PhaseSpec(name="one", script=Path("x"))]), out)
        session.state["one"] = state
        return session

    def test_the_phase_that_ran_is_interrupted(self, tmp_path: Path) -> None:
        session = self.session(tmp_path, PhaseState.RUNNING)
        assert session.give_up(Stop.by_limit(9)) == Exit.TIMED_OUT
        assert (tmp_path / "status").read_text() == "8\n"
        verdict = Verdict.from_json((tmp_path / "phases.json").read_text())
        assert verdict.timed_out
        assert verdict.phases[0].state is PhaseState.INTERRUPTED
        assert verdict.phases[0].error == "the run ended before this phase did"

    def test_a_written_verdict_stands(self, tmp_path: Path) -> None:
        """Only the teardown hung: the run passed, and still does."""
        session = self.session(tmp_path, PhaseState.PASSED)
        session.write_output()
        assert session.give_up(Stop.by_limit(9)) == Exit.PASSED
        assert (tmp_path / "status").read_text() == "0\n"

    def test_an_earlier_stop_keeps_its_reason(self, tmp_path: Path) -> None:
        session = self.session(tmp_path, PhaseState.PENDING)
        session.stopped = Stop.by_request()
        assert session.give_up(Stop.by_limit(9)) == Exit.STOPPED
