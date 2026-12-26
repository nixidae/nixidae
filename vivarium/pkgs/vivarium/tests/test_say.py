"""What the runner says about one guest reaches `events.jsonl` with that guest's name."""

from __future__ import annotations

import contextvars
import io
import threading
from pathlib import Path

import anyio
import anyio.to_thread
from vivarium.events import Event, Kind, Level
from vivarium.session import Session
from vivarium.spec import Spec
from vivarium_runner import Machine, Machines


class Collect:
    def __init__(self) -> None:
        self.events: list[Event] = []

    def emit(self, event: Event) -> None:
        self.events.append(event)

    def close(self) -> None:
        pass


class Stuck(Machine):
    """A guest whose poweroff fails."""

    def __init__(self) -> None:
        pass

    @property
    def name(self) -> str:
        return "cp"

    async def shutdown(self, *, kill: bool = False) -> None:
        raise RuntimeError("the agent hung up")


def session(tmp_path: Path, sink: Collect) -> Session:
    return Session(Spec(machines=[], phases=[]), tmp_path / "out", sink=sink)


def test_a_guest_that_does_not_shut_down_cleanly_is_an_error_by_name(tmp_path: Path) -> None:
    sink = Collect()
    run = session(tmp_path, sink)
    run.vms = Machines({"cp": Stuck()})
    anyio.run(run.teardown)
    [event] = sink.events
    assert (event.kind, event.level, event.machine) == (Kind.ERROR, Level.ERROR, "cp")
    assert event.text == "cp did not shut down cleanly: the agent hung up"


def test_say_is_output_of_the_phase_with_the_guest_s_name(tmp_path: Path) -> None:
    """As a print in that phase, so an `exec` reply has it too."""
    sink = Collect()
    run = session(tmp_path, sink)
    reply = io.StringIO()
    with run._capture("cluster", copy=reply):
        run._say("cp", "[k8s] cp: control plane is up")
    [event] = sink.events
    assert (event.kind, event.phase, event.machine) == (Kind.OUTPUT, "cluster", "cp")
    assert event.text == "[k8s] cp: control plane is up"
    assert reply.getvalue() == "[k8s] cp: control plane is up\n"


def said(sink: Collect) -> list[tuple[str | None, str]]:
    return [(event.phase, event.text) for event in sink.events]


def test_a_print_of_several_arguments_is_one_line(tmp_path: Path) -> None:
    """`print` writes each argument and each separator on its own."""
    sink = Collect()
    run = session(tmp_path, sink)
    reply = io.StringIO()
    with run._capture("cluster", copy=reply):
        print("rtt", "before", 40)
        print("two\nlines", "here")
    assert said(sink) == [("cluster", "rtt before 40"), ("cluster", "two"), ("cluster", "lines here")]
    assert reply.getvalue() == "rtt before 40\ntwo\nlines here\n"


def test_a_line_with_no_newline_comes_out_when_the_capture_ends(tmp_path: Path) -> None:
    sink = Collect()
    run = session(tmp_path, sink)
    with run._capture("outer"):
        print("outer", end=" ")
        with run._capture("inner"):
            print("inner", "rest", end="")
        print("whole")
    assert said(sink) == [("inner", "inner rest"), ("outer", "outer whole")]


def test_phases_that_print_at_once_keep_their_own_lines(tmp_path: Path) -> None:
    sink = Collect()
    run = session(tmp_path, sink)
    half, done = anyio.Event(), anyio.Event()

    async def first() -> None:
        with run._capture("first"):
            print("one", end=" ")
            half.set()
            await done.wait()
            print("two")

    async def second() -> None:
        await half.wait()
        with run._capture("second"):
            print("three", "four")
        done.set()

    async def both() -> None:
        async with anyio.create_task_group() as group:
            group.start_soon(first)
            group.start_soon(second)

    anyio.run(both)
    assert said(sink) == [("second", "three four"), ("first", "one two")]


def test_threads_of_one_phase_keep_their_own_lines(tmp_path: Path) -> None:
    sink = Collect()
    run = session(tmp_path, sink)
    half, done = threading.Event(), threading.Event()

    def first() -> None:
        print("one", end=" ")
        half.set()
        done.wait(10)
        print("two")

    def second() -> None:
        half.wait(10)
        print("three", "four")
        done.set()

    async def phase() -> None:
        with run._capture("cases"):
            async with anyio.create_task_group() as group:
                group.start_soon(anyio.to_thread.run_sync, first)
                group.start_soon(anyio.to_thread.run_sync, second)

    anyio.run(phase)
    assert said(sink) == [("cases", "three four"), ("cases", "one two")]


def test_a_task_from_outside_the_captures_prints_whole_lines(tmp_path: Path) -> None:
    sink = Collect()
    run = session(tmp_path, sink)
    outside = contextvars.copy_context()
    with run._capture("cluster"):
        outside.run(print, "from", "outside")
        outside.run(print, "no newline", end="")
    assert said(sink) == [(None, "from outside"), (None, "no newline")]
