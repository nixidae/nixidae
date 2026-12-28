"""Reaching into a live session: breakpoints and injected Python.

Changing a phase in Nix costs an evaluation and a new store path, and
changing a guest costs a new image. So the fast loop does neither: the
run pauses at a breakpoint with the guests up, and Python is sent into
it. `exec` runs code with top-level `await`, `inject` runs a file from
the working tree, `pytest` runs tests from it, `run` runs a declared
phase, `continue` resumes. `exec` and `inject` also reach a run that is
not paused, beside the phases that are running.

    vivarium ctl --out o exec 'print((await one.succeed("systemctl --failed")).stdout)'
    vivarium ctl --out o inject ./scratch.py
    vivarium ctl --out o pytest ./tests/chaos -- -k etcd
    vivarium ctl --out o continue

The operations are the MCP server's tools as well; it is one more
client of `<out>/control.sock`.

**The socket runs arbitrary code as the user who started the run.** It
is created mode 0600 in the output directory. A sandboxed check runs
with `--no-control` and has none.

Every operation is an event, code included, so `events.jsonl` says
what was done to the guests by hand and not only what the phases did.
"""

from __future__ import annotations

import ast
import contextlib
import inspect
import io
import json
import math
import os
import shlex
import sys
import tempfile
import threading
import traceback
from dataclasses import asdict, dataclass, fields, replace
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, get_args

import anyio
from pydantic import ValidationError
from vivarium_runner import MachineError, unixpath
from vivarium_runner.control import CommandResult
from vivarium_runner.forward import InboundJson, Rule
from vivarium_runner.machine import SwitchAction

from . import exports, places
from .events import Kind, Level
from .exits import Exit
from .phases import DONE, IllegalMove, ReloadRefused, Stop
from .session import CasesFailed, load_phase
from .spec import PytestSpec, Spec, SpecError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Iterator
    from contextlib import AbstractContextManager
    from types import ModuleType

    from anyio.abc import ByteStream, TaskStatus

    from .feed import Feed
    from .limit import RunLimit
    from .session import Session

SOCKET: Final = "control.sock"
RUN_FILE: Final = "run.json"

READY: Final = "ready"
"""The pause of an environment (`--hold`): every phase passed, and the
guests stay up until `stop`, which then ends the run with its verdict."""


class Op(StrEnum):
    STATE = "state"
    EXEC = "exec"
    INJECT = "inject"
    RUN = "run"
    PYTEST = "pytest"
    CONTINUE = "continue"
    STOP = "stop"
    RELOAD = "reload"
    """A new spec of the same test: its phases replace the run's, and
    the guests stay. `vivarium reload` evaluates it and sends this."""
    WATCH = "watch"
    """Not one reply: the run's channel events, one JSON object a line,
    until the run ends. `vivarium monitor` reads it."""
    SEGMENT = "segment"
    """`NAME [ACTION [MEMBER]]`: cut, restore or capture one segment, or
    show it. `segment_request` reads the arg."""
    SWITCH = "switch"
    """A system the host built, into one guest and switched to: the arg is
    a `SwitchRequest`. `vivarium switch` evaluates it and sends this."""
    ENV = "env"
    """The variables the phases exported (`vms.export`), as a JSON object
    in `result`. `vivarium env` and `vivarium shell` send this."""


class SegmentAction(StrEnum):
    SHOW = "show"
    CUT = "cut"
    RESTORE = "restore"
    CAPTURE = "capture"
    END_CAPTURE = "end-capture"


@dataclass(frozen=True, slots=True)
class SegmentRequest:
    name: str
    action: SegmentAction
    member: str | None = None


def segment_request(arg: str) -> SegmentRequest:
    """`NAME [ACTION [MEMBER]]`, the arg of `segment`. Raises ValueError."""
    words = shlex.split(arg)
    if not 1 <= len(words) <= 3:
        raise ValueError(f"segment takes NAME [ACTION [MEMBER]], not {arg!r}")
    try:
        action = SegmentAction(words[1]) if len(words) > 1 else SegmentAction.SHOW
    except ValueError:
        raise ValueError(f"no segment action {words[1]!r}; have {', '.join(SegmentAction)}") from None
    member = words[2] if len(words) > 2 else None
    if member is not None and action not in (SegmentAction.CUT, SegmentAction.RESTORE):
        raise ValueError(f"{action} takes no member")
    return SegmentRequest(words[0], action, member)


SWITCH_ACTIONS: Final[tuple[SwitchAction, ...]] = get_args(SwitchAction.__value__)


@dataclass(frozen=True, slots=True)
class SwitchRequest:
    """The arg of `switch`: `registration` into `node`'s store, then `system`."""

    node: str
    system: str
    """The system's store path."""
    registration: str
    """The closure's registration, for `Machine.add_closure`."""
    action: SwitchAction = "switch"
    inbound: list[InboundJson] | None = None
    """The node's new `vivarium.inbound`, applied by difference; None leaves the forwards be."""

    def encode(self) -> str:
        return json.dumps(asdict(self))

    def rules(self) -> list[Rule] | None:
        return None if self.inbound is None else [Rule.from_json(entry) for entry in self.inbound]

    @classmethod
    def decode(cls, arg: str) -> SwitchRequest:
        """Raises ValueError."""
        raw = json.loads(arg)
        if not isinstance(raw, dict) or not all(
            isinstance(raw.get(key), str) for key in ("node", "system", "registration")
        ):
            raise ValueError(f"switch takes a node, a system and a registration, not {arg!r}")
        action = next((known for known in SWITCH_ACTIONS if known == raw.get("action")), None)
        if action is None:
            raise ValueError(f"no switch action {raw.get('action')!r}; have {', '.join(SWITCH_ACTIONS)}")
        asked = cls(raw["node"], raw["system"], raw["registration"], action, raw.get("inbound"))
        try:
            asked.rules()
        except (KeyError, TypeError) as error:
            raise ValueError(f"switch: inbound is not a list of vivarium.inbound entries: {error}") from error
        return asked


@dataclass
class Reply:
    ok: bool
    output: str = ""
    result: str | None = None
    error: str | None = None
    state: dict[str, str] | None = None
    pause: str | None = None
    """Why the run is paused, as `state` answers it: `before later`."""
    errors: dict[str, str] | None = None
    """Each failed phase's error, as `state` answers it."""
    refused: bool = False
    """Whether the run refused the request, apart from a request that ran
    and failed."""

    @classmethod
    def refuse(cls, error: str) -> Reply:
        return cls(ok=False, refused=True, error=error)

    @property
    def status(self) -> Exit:
        """The exit status of `ctl` for this reply."""
        if self.ok:
            return Exit.PASSED
        return Exit.REFUSED if self.refused else Exit.FAILED

    def encode(self) -> bytes:
        return json.dumps(asdict(self)).encode() + b"\n"

    @classmethod
    def decode(cls, line: bytes) -> Reply:
        """A reply from a run of any vivarium. The CLI on PATH and the
        runner of a run are built apart, so a field this one does not know
        is dropped, not an error."""
        raw = json.loads(line)
        known = {f.name for f in fields(cls)}
        return cls(**{key: value for key, value in raw.items() if key in known})


# ── pure ────────────────────────────────────────────────────────────


def split_last_expression(source: str) -> tuple[ast.Module, ast.Expression | None]:
    """The statements, and the final expression if the code ends in one.

    What a REPL does: `await one.succeed("hostname")` should answer with
    the hostname, not with nothing, so a trailing expression is split off
    and evaluated for its value.
    """
    tree = ast.parse(source, mode="exec")
    if tree.body and isinstance(last := tree.body[-1], ast.Expr):
        tree.body.pop()
        return tree, ast.Expression(body=last.value)
    return tree, None


@dataclass(frozen=True, slots=True)
class Request:
    """One request on the socket."""

    op: Op
    arg: str = ""
    reload: tuple[Path, ...] = ()
    """`inject` and `pytest`: working-tree directories to import from
    first, their modules dropped. Absent from an older client's request."""
    stream: bool = False
    """`exec`, `inject` and `pytest`: send the output as it comes, one
    `{"chunk": ...}` line each, before the reply. An older runner ignores
    it and sends the reply alone."""

    def encode(self) -> bytes:
        document: dict[str, object] = {"op": str(self.op), "arg": self.arg}
        if self.reload:
            document["reload"] = [str(path) for path in self.reload]
        if self.stream:
            document["stream"] = True
        return json.dumps(document).encode() + b"\n"


RELOADS: Final = frozenset({Op.INJECT, Op.PYTEST})

STREAMS: Final = frozenset({Op.EXEC, Op.INJECT, Op.PYTEST})
"""The ops whose output a client may take as it comes."""


def parse_request(line: bytes) -> Request:
    """One request: `{"op": ..., "arg": ..., "reload": [...]}`. Raises ValueError."""
    try:
        raw = json.loads(line)
    except json.JSONDecodeError as error:
        raise ValueError(f"not JSON: {error}") from None
    if not isinstance(raw, dict):
        raise ValueError("a request is a JSON object")
    try:
        op = Op(raw.get("op"))
    except ValueError:
        raise ValueError(f"no such op {raw.get('op')!r}; have {', '.join(Op)}") from None
    arg = raw.get("arg", "")
    if not isinstance(arg, str):
        raise ValueError("arg is a string")
    if op in (Op.EXEC, Op.INJECT, Op.RUN, Op.PYTEST, Op.RELOAD, Op.SEGMENT, Op.SWITCH) and not arg:
        raise ValueError(f"{op} needs an arg")
    reload = raw.get("reload", [])
    if not isinstance(reload, list) or not all(isinstance(path, str) and Path(path).is_absolute() for path in reload):
        raise ValueError("reload is a list of absolute directories")
    if reload and op not in RELOADS:
        raise ValueError(f"reload is for {' and '.join(sorted(RELOADS))}, not {op}")
    stream = raw.get("stream", False)
    if not isinstance(stream, bool):
        raise ValueError("stream is true or false")
    return Request(op, arg, tuple(Path(path) for path in reload), stream=stream and op in STREAMS)


def provided(directory: Path) -> set[str]:
    """The top-level modules a directory on `sys.path` provides."""
    modules = {path.stem for path in directory.glob("*.py")}
    packages = {path.parent.name for path in directory.glob("*/__init__.py")}
    return modules | packages


def forget(names: set[str], modules: dict[str, ModuleType]) -> list[str]:
    """Drop each named module and its submodules from `modules`; the names
    dropped, sorted."""
    dropped = sorted(key for key in modules if key in names or key.split(".", 1)[0] in names)
    for key in dropped:
        del modules[key]
    return dropped


# ── the console ─────────────────────────────────────────────────────


class Console:
    """Python run against the session, one namespace for all of it.

    A name bound by one `exec` is there for the next, the way a REPL
    keeps its variables: finding a pid in one call and killing it in the
    next is the ordinary shape of poking at a failure.
    """

    def __init__(
        self,
        namespace: dict[str, Any],
        capture: Callable[[io.StringIO], AbstractContextManager[object]] = contextlib.redirect_stdout,
    ) -> None:
        self.namespace = namespace
        # What sends a print to the reply. The session's, in a run: see
        # `Session._capture`.
        self.capture = capture

    async def execute(self, source: str, chunk: Callable[[str], None] | None = None) -> Reply:
        output = _Tee(chunk)
        flags = ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
        try:
            body, last = split_last_expression(source)
            with self.capture(output):
                await _run(compile(body, "<uml ctl>", "exec", flags=flags), self.namespace)
                result = None
                if last is not None:
                    result = await _run(compile(last, "<uml ctl>", "eval", flags=flags), self.namespace)
        except Exception:  # noqa: BLE001 -- the caller's code; its failure is the reply
            return Reply(ok=False, output=output.getvalue(), error=traceback.format_exc())
        return Reply(
            ok=True,
            output=output.getvalue(),
            result=None if result is None else repr(result),
        )


class _Tee(io.StringIO):
    """A reply's output, and each write handed on as it happens: what a
    streaming client prints at once.

    `chunk` belongs to the event loop's thread. A print from a thread the
    sent code started crosses back through `anyio.from_thread`; from a
    thread anyio did not start, it reaches only the reply."""

    def __init__(self, chunk: Callable[[str], None] | None) -> None:
        super().__init__()
        self._chunk = chunk
        self._thread = threading.get_ident()

    def write(self, text: str) -> int:
        if self._chunk is not None and text:
            if threading.get_ident() == self._thread:
                self._chunk(text)
            else:
                with contextlib.suppress(RuntimeError):
                    anyio.from_thread.run_sync(self._chunk, text)
        return super().write(text)


async def _run(code: Any, namespace: dict[str, Any]) -> Any:
    # With top-level await allowed, `eval` hands back a coroutine when the
    # code awaited anything, and the value itself when it did not.
    value = eval(code, namespace)  # noqa: S307 -- running the caller's code is the feature
    if code.co_flags & inspect.CO_COROUTINE:
        value = await value
    return value


@contextlib.contextmanager
def reachable(path: Path) -> Iterator[str]:
    """A name for the socket at `path` that fits in `sun_path`.

    `--out` can be deeper than that. `/proc/self/fd/<directory>/<name>` is
    the same file under a short name, and is needed only to bind and to
    connect: unlink and chmod take any length. macOS has no `/proc`, so
    there the short name goes through a symlink to the directory in /tmp.
    """
    if unixpath.fits(path):
        yield str(path)
        return
    if sys.platform != "linux":
        with tempfile.TemporaryDirectory(prefix="vivarium-", dir="/tmp") as short:
            link = Path(short) / "d"
            link.symlink_to(path.parent)
            yield f"{link}/{path.name}"
        return
    directory = os.open(path.parent, os.O_PATH | os.O_DIRECTORY)
    try:
        yield f"/proc/self/fd/{directory}/{path.name}"
    finally:
        os.close(directory)


_GONE: Final = (anyio.BrokenResourceError, anyio.ClosedResourceError)
"""What a stream raises when its client left. Never the run's error."""


async def _receive_line(stream: ByteStream) -> bytes:
    """The request line, or nothing when the client left before it."""
    buffer = b""
    while b"\n" not in buffer:
        try:
            buffer += await stream.receive()
        except anyio.EndOfStream:
            break
        except _GONE:
            return b""
    return buffer.split(b"\n", 1)[0]


def _streams(line: bytes) -> bool:
    try:
        return parse_request(line).stream
    except ValueError:
        return False


def _is_watch(line: bytes) -> bool:
    try:
        return parse_request(line).op is Op.WATCH
    except ValueError:
        return False


# ── the controller ──────────────────────────────────────────────────


class Use(StrEnum):
    """What a printed command is for: the key `run.json` is read by."""

    MONITOR = "monitor"
    EXEC = "exec"
    INJECT = "inject"
    STATE = "state"
    CONTINUE = "continue"
    STOP = "stop"
    SWITCH = "switch"
    RELOAD = "reload"


ORIGIN: Final = "VIVARIUM_ORIGIN"
"""The environment variable the `vivarium` CLI sets for a run it starts."""

PARENT: Final = "VIVARIUM_PARENT"
"""A pid whose exit ends the run as SIGHUP does. `vivarium-mcp` sets its own
pid for a run it starts: the run then goes down with the server."""


@dataclass(frozen=True, slots=True)
class Origin:
    """How the `vivarium` CLI started a run: what `vivarium switch` needs to
    evaluate it again. Only a run started by attribute has one."""

    cli: Path
    attr: str
    file: Path

    def to_json(self) -> str:
        return json.dumps({"cli": str(self.cli), "attr": self.attr, "file": str(self.file)})

    @classmethod
    def from_json(cls, text: str) -> Origin:
        """Raises ValueError on anything but the three absolute fields."""
        raw = json.loads(text)
        if not isinstance(raw, dict) or not all(isinstance(raw.get(key), str) for key in ("cli", "attr", "file")):
            raise ValueError(f"{ORIGIN} is not an origin: {text!r}")
        origin = cls(Path(raw["cli"]), raw["attr"], Path(raw["file"]))
        if not (origin.cli.is_absolute() and origin.file.is_absolute()):
            raise ValueError(f"{ORIGIN} names a relative path: {text!r}")
        return origin


@dataclass(frozen=True, slots=True)
class Command:
    """One command line that reaches a run, kept as argv until printed."""

    use: Use
    what: str
    argv: tuple[str, ...]

    @property
    def line(self) -> str:
        return shlex.join(self.argv)

    @property
    def needs_socket(self) -> bool:
        """Every command but the monitor talks to `control.sock`; the
        monitor also follows `events.jsonl`."""
        return self.use is not Use.MONITOR


def commands(vivarium: Path, out: Path, origin: Origin | None = None, node: str | None = None) -> list[Command]:
    """Each command that reaches the run in `out`, with what it does.

    The run prints them, so an agent that reads the run's output can copy
    one as it is: absolute paths, no PATH, no knowledge of vivarium.

    A run the `vivarium` CLI started names that CLI in every line, so the
    lines and the skill use one name; the CLI's `ctl` and `monitor` are the
    runner's own code. A run by `nix run` names its runner. `switch` and
    `reload` only with an origin: a run by `nix run` cannot be evaluated
    again, and a line with placeholders is not one to copy. Neither needs an
    attribute: both read the origin back from `run.json`."""
    tool = str(vivarium if origin is None else origin.cli)
    ctl = (tool, "ctl", "--out", str(out))
    again: list[Command] = []
    if origin is not None:
        reload = (tool, "reload", "--out", str(out))
        again.append(Command(Use.RELOAD, "evaluate again and take the edited phases", reload))
    if origin is not None and node is not None:
        argv = (tool, "switch", "--out", str(out), "--node", node, "--module", "./module.nix")
        again.append(Command(Use.SWITCH, f"add a module to {node} and switch it", argv))
    return [
        Command(
            Use.MONITOR,
            "wait for a pause or the verdict (exits 4 at a pause)",
            (tool, "monitor", str(out), "--quiet"),
        ),
        Command(Use.EXEC, "run Python against the guests", (*ctl, "exec", "print(list(vms))")),
        Command(Use.INJECT, "run a file's `async def test(vms)`", (*ctl, "inject", "./check.py")),
        Command(Use.STATE, "each phase's state", (*ctl, "state")),
        Command(Use.CONTINUE, "resume a paused run", (*ctl, "continue")),
        Command(Use.STOP, "end the run; at ready, with its verdict", (*ctl, "stop")),
        *again,
    ]


@dataclass(frozen=True, slots=True)
class RunFile:
    """`<out>/run.json`: how to reach a run, written before its first guest boots.

    A caller reads this instead of the run's output. Static on purpose:
    the run's progress is in `phases.json` and `ctl state`."""

    pid: int
    out: Path
    vivarium: Path
    socket: Path | None
    """`None` for a run with no control socket (`--no-control`)."""
    commands: tuple[Command, ...]
    origin: Origin | None = None
    test: Subject | None = None

    def command(self, use: Use) -> Command | None:
        return next((c for c in self.commands if c.use is use), None)

    def to_json(self) -> str:
        document = {
            "pid": self.pid,
            "out": str(self.out),
            "vivarium": str(self.vivarium),
            "socket": None if self.socket is None else str(self.socket),
            "test": None if self.test is None else self.test.to_dict(),
            # `command` beside `argv` for a shell reader: `jq -r` gives a line to paste.
            "commands": [
                {"use": str(c.use), "what": c.what, "argv": list(c.argv), "command": c.line} for c in self.commands
            ],
            "origin": None if self.origin is None else json.loads(self.origin.to_json()),
        }
        return json.dumps(document, indent=2) + "\n"

    @classmethod
    def from_json(cls, text: str) -> RunFile:
        raw = json.loads(text)
        return cls(
            pid=int(raw["pid"]),
            out=Path(raw["out"]),
            vivarium=Path(raw["vivarium"]),
            socket=None if raw["socket"] is None else Path(raw["socket"]),
            commands=tuple(Command(Use(c["use"]), str(c["what"]), tuple(c["argv"])) for c in raw["commands"]),
            origin=None if raw.get("origin") is None else Origin.from_json(json.dumps(raw["origin"])),
            test=None if raw.get("test") is None else Subject.from_dict(raw["test"]),
        )


@dataclass(frozen=True, slots=True)
class Subject:
    """The test the run in `run.json` runs, so a tool finds its way without
    reading the spec."""

    name: str
    guests: tuple[str, ...]
    phases: tuple[str, ...]
    spec: Path | None = None
    """`None` for a session driven with no spec file, as a test drives one."""

    def to_dict(self) -> dict[str, object]:  # object: a JSON document of mixed values
        return {
            "name": self.name,
            "guests": list(self.guests),
            "phases": list(self.phases),
            "spec": None if self.spec is None else str(self.spec),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Subject:  # Any: parsed JSON, checked field by field here
        return cls(
            name=str(raw["name"]),
            guests=tuple(str(g) for g in raw["guests"]),
            phases=tuple(str(p) for p in raw["phases"]),
            spec=None if raw.get("spec") is None else Path(raw["spec"]),
        )

    @classmethod
    def of(cls, session: Session, spec: Path | None = None) -> Subject:
        return cls(
            name=session.spec.name,
            guests=tuple(machine["name"] for machine in session.spec.machines),
            phases=tuple(phase.name for phase in session.spec.phases),
            spec=spec,
        )


def run_file(
    vivarium: Path,
    out: Path,
    pid: int,
    *,
    control: bool,
    origin: Origin | None = None,
    node: str | None = None,
    test: Subject | None = None,
) -> RunFile:
    """The run file of a run in `out`; with no socket, only what works without one."""
    return RunFile(
        pid=pid,
        out=out,
        vivarium=vivarium,
        socket=places.run_directory(out) / SOCKET if control else None,
        commands=tuple(c for c in commands(vivarium, out, origin, node) if control or not c.needs_socket),
        origin=origin,
        test=test,
    )


def first_guest(session: Session) -> str | None:
    """The guest a printed `switch` names; the caller edits it as needed."""
    return next((machine["name"] for machine in session.spec.machines), None)


def vivarium_command(session: Session) -> Path:
    """The runner executable of this run: the printed commands use it, so
    a command always speaks the socket protocol of the run it reaches."""
    if session.spec.vivarium is not None:
        return session.spec.vivarium / "bin" / "vivarium-runner"
    return Path(sys.argv[0]).resolve()


class Controller:
    """Serves the socket for a whole drive; pauses when told to.

    `exec` and `inject` run at any time, beside the running phases: the
    caller chose to touch those guests, and prints go to the reply by
    task, not by swapping `sys.stdout`. `run` and `pytest` wait for a
    pause, because the scheduler owns the phases and pytest is not
    reentrant.
    """

    ANY_TIME: Final = frozenset({Op.STATE, Op.EXEC, Op.INJECT, Op.STOP, Op.WATCH, Op.SEGMENT, Op.SWITCH, Op.ENV})

    def __init__(
        self,
        session: Session,
        stop: Callable[[], None] | None = None,
        origin: Origin | None = None,
        feed: Feed | None = None,
        limit: RunLimit | None = None,
    ) -> None:
        """`stop` cancels the drive; without it, `stop` is refused. `origin`
        adds `switch` to the printed commands. `feed` serves `watch`;
        without it, `watch` is refused. `limit` stands still while paused."""
        self.session = session
        self.limit = limit
        self.origin = origin
        self.feed = feed
        self._stop = stop
        self._stopping = False
        self.path = places.prepare(session.out) / SOCKET
        self.console = Console(self._namespace(), lambda copy: session._capture("exec", copy))
        self._resume: anyio.Event | None = None
        self._pause: str | None = None
        self._continuing = False
        self.ended = False
        """`stop` came at ready: the environment ends with its verdict."""

    def _namespace(self) -> dict[str, Any]:
        return {"session": self.session, "anyio": anyio}

    @property
    def paused(self) -> bool:
        return self._resume is not None

    @property
    def ready(self) -> bool:
        return self._pause == READY

    async def serve(self, *, task_status: TaskStatus[None] = anyio.TASK_STATUS_IGNORED) -> None:
        """Listen until cancelled. Run beside the drive, like `follow`.

        Started with `task_group.start`, so the socket exists before the
        first guest boots: a client that sees the pause message can
        always connect.
        """
        self.session.out.mkdir(parents=True, exist_ok=True)
        self.path.unlink(missing_ok=True)
        with reachable(self.path) as name:
            listener = await anyio.create_unix_listener(name)
        self.path.chmod(0o600)
        task_status.started()
        try:
            await listener.serve(self._client)
        finally:
            with anyio.CancelScope(shield=True):
                await listener.aclose()
            self.path.unlink(missing_ok=True)

    async def pause(self, reason: str) -> None:
        """Hold the drive here until a client says `continue`."""
        self._resume = anyio.Event()
        self._pause = reason
        self._bind_guests()
        if reason == READY:
            self.session.emit(
                Kind.READY,
                "ready; the guests stay up until the run is stopped",
                level=Level.ERROR,
                socket=str(self.path),
            )
        else:
            self.session.emit(
                Kind.PAUSED,
                f"paused {reason}; the guests stay up until the run is resumed",
                level=Level.ERROR,
                reason=reason,
                socket=str(self.path),
            )
        # At the pause's level, so `--quiet` shows them when they matter.
        self.announce(Level.ERROR)
        try:
            with contextlib.nullcontext() if self.limit is None else self.limit.held():
                await self._resume.wait()
        finally:
            self._resume = None
            self._pause = None
        self.session.emit(Kind.RESUMED, f"resumed, paused {reason}", reason=reason)

    def announce(self, level: Level = Level.INFO) -> None:
        """The command lines that reach this run, one event each."""
        out = self.session.out.resolve()
        for command in commands(vivarium_command(self.session), out, self.origin, first_guest(self.session)):
            self.session.emit(Kind.NOTE, f"{command.what}: {command.line}", level=level, command=command.what)

    def _bind_guests(self) -> None:
        """`vms` and each guest by name, once the guests exist."""
        if self.session.vms is not None:
            self.console.namespace.setdefault("vms", self.session.vms)
            for name, vm in self.session.vms.items():
                self.console.namespace.setdefault(name, vm)

    async def _client(self, stream: ByteStream) -> None:
        async with stream:
            line = await _receive_line(stream)
            if not line:
                return
            if self.feed is not None and _is_watch(line):
                await self._watch(stream, self.feed)
                return
            if _streams(line):
                reply = await self._streamed(stream, line)
            else:
                reply = await self.handle(line)
            try:
                await stream.send(reply.encode())
            except _GONE:
                # Measured (nixidae/nixidae#1166): `ctl ... | head` closed
                # the pipe, and the send error ended the run.
                self.session.emit(Kind.NOTE, "control: the client left before its reply", level=Level.DETAIL)
        # After the reply, not in `handle`: resuming lets the drive
        # finish, and a finished drive cancels this server -- measured,
        # the client of a `continue` got no reply at all.
        if self._continuing and self._resume is not None:
            self._continuing = False
            self._resume.set()
        if self._stopping and self.ready and self._resume is not None:
            # Every phase passed: the hold ends as the run would have, verdict and all.
            self._stopping = False
            self.ended = True
            self.session.emit(Kind.NOTE, "ctl stop: the environment goes down")
            self._resume.set()
        elif self._stopping and self._stop is not None:
            self._stopping = False
            self.session.stopped = self.session.stopped or Stop.by_request()
            self.session.emit(Kind.NOTE, "ctl stop: tearing the guests down")
            self._stop()

    async def _streamed(self, stream: ByteStream, line: bytes) -> Reply:
        """`handle`, with each piece of output sent as it comes."""
        send, receive = anyio.create_memory_object_stream[str](math.inf)

        async def pump() -> None:
            async with receive:
                async for chunk in receive:
                    try:
                        await stream.send(json.dumps({"chunk": chunk}).encode() + b"\n")
                    except _GONE:
                        # The client left; the code it sent runs to its end.
                        continue

        async with anyio.create_task_group() as group:
            group.start_soon(pump)
            try:
                reply = await self.handle(line, chunk=send.send_nowait)
            finally:
                send.close()
        return reply

    async def _watch(self, stream: ByteStream, feed: Feed) -> None:
        with feed.watch() as events:
            async for item in events:
                try:
                    await stream.send(json.dumps(item).encode() + b"\n")
                except _GONE:
                    return

    async def handle(self, line: bytes, chunk: Callable[[str], None] | None = None) -> Reply:
        try:
            asked = parse_request(line)
        except ValueError as error:
            return Reply.refuse(str(error))
        op, arg = asked.op, asked.arg
        self.session.emit(Kind.NOTE, f"control: {op} {arg}".rstrip(), level=Level.DETAIL, op=str(op), arg=arg)
        if op is Op.STATE:
            return Reply(
                ok=True,
                state=self._state(),
                result=READY if self.ready else "paused" if self.paused else "running",
                pause=self._pause,
                errors=dict(self.session.errors) or None,
            )
        if op is Op.ENV:
            sink = None if self.session.vms is None else self.session.vms.exports
            values = {} if sink is None else sink.values
            return Reply(ok=True, result=exports.encode(values))
        if op is Op.WATCH:
            # A feed answers on the stream, in `_client`, before this.
            return Reply.refuse("this run serves no watch")
        if op is Op.STOP:
            if self._stop is None:
                return Reply.refuse("this run cannot be stopped through its socket")
            self._stopping = True
            return Reply(ok=True, result="stopping")
        if op not in self.ANY_TIME and not self.paused:
            return Reply.refuse(f"{op} only while paused; the run is running")
        if op in (Op.INJECT, Op.SEGMENT, Op.SWITCH) and self.session.vms is None:
            return Reply.refuse("no guests are up yet")
        if op is Op.SEGMENT:
            return await self._segment(arg)
        if op is Op.SWITCH:
            return self._record("switch", await self._switch(arg))
        self._bind_guests()
        if op is Op.CONTINUE:
            self._continuing = True
            return Reply(ok=True)
        if op is Op.EXEC:
            return self._record("exec", await self.console.execute(arg, chunk))
        if op is Op.INJECT:
            self._reload(asked.reload)
            return self._record(f"inject:{Path(arg).name}", await self._inject(arg, chunk))
        if op is Op.PYTEST:
            self._reload(asked.reload)
            return await self._pytest(arg, chunk)
        if op is Op.RELOAD:
            return await self._reload_spec(Path(arg))
        return await self._run(arg)

    async def _switch(self, arg: str) -> Reply:
        """The closure into the guest's store, then the switch."""
        vms = self.session.vms
        if vms is None:
            return Reply.refuse("no guests are up yet")
        try:
            asked = SwitchRequest.decode(arg)
            guest = vms[asked.node]
        except (ValueError, KeyError) as error:
            return Reply.refuse(f"switch: {error}")

        async def switch() -> CommandResult:
            await guest.add_closure(asked.registration)
            return await guest.switch_to(asked.system, asked.action)

        wanted = asked.rules()
        try:
            done = await (switch() if wanted is None else guest.switch_inbound(wanted, switch))
        except MachineError as error:
            return Reply(ok=False, error=str(error))
        # switch-to-configuration reports on stderr.
        return Reply(ok=True, output="\n".join(filter(None, [done.stdout, done.stderr])))

    async def _segment(self, arg: str) -> Reply:
        """Cut, restore or capture a segment, then show it."""
        vms = self.session.vms
        if vms is None:
            return Reply.refuse("no guests are up yet")
        try:
            asked = segment_request(arg)
            lan = vms.segment(asked.name)
        except (ValueError, MachineError) as error:
            return Reply.refuse(str(error))
        try:
            match asked.action:
                case SegmentAction.CUT:
                    await lan.cut(asked.member)
                case SegmentAction.RESTORE:
                    await lan.restore(asked.member)
                case SegmentAction.CAPTURE:
                    await lan.capture()
                case SegmentAction.END_CAPTURE:
                    await lan.end_capture()
                case SegmentAction.SHOW:
                    pass
        except ValueError as error:
            return Reply.refuse(str(error))
        except MachineError as error:
            return Reply(ok=False, error=str(error))
        cut = ", ".join(lan.cut_members) or "nothing"
        capture = f"capturing to {lan.capturing}" if lan.capturing else "not capturing"
        kind = "hub" if lan.is_hub else "direct pair"
        return Reply(ok=True, result=f"{lan.name}: {kind} of {', '.join(lan.members)}; cut: {cut}; {capture}")

    def _record(self, source: str, reply: Reply) -> Reply:
        """What injected code raised, into the event stream as well as
        the reply: the record of a run includes what was done to it by
        hand. Its prints are events already, through `Session._capture`."""
        if reply.error:
            self.session.emit(Kind.ERROR, reply.error.rstrip(), level=Level.ERROR, phase=source)
        return reply

    def _reload(self, directories: tuple[Path, ...]) -> None:
        """Each directory first on `sys.path`, and the modules it provides
        dropped, so the next import reads the working tree and not the
        store copy the run imported. nixidae/nixidae#851."""
        for directory in directories:
            dropped = forget(provided(directory), sys.modules)
            if str(directory) in sys.path:
                sys.path.remove(str(directory))
            sys.path.insert(0, str(directory))
            self.session.emit(
                Kind.NOTE,
                f"reload {directory}: dropped {', '.join(dropped) or 'nothing'}",
                level=Level.DETAIL,
                reload=str(directory),
                dropped=dropped,
            )

    async def _reload_spec(self, path: Path) -> Reply:
        """The phases of the spec at `path` in place of the run's.

        A phase run after this, by the drive or by `run`, is the new one;
        one that ran keeps its verdict until it runs again. A new
        `pythonPath` directory goes first on `sys.path`, as `--reload` does."""
        old = self.session.spec
        try:
            spec = Spec.read(path)
            done = self.session.reload(spec)
            # A template the new spec adds boots from the new closure.
            self.session.roots.hold(path)
        except ReloadRefused as error:
            return Reply.refuse(f"reload {path}: {error}")
        except (OSError, json.JSONDecodeError, ValidationError, SpecError) as error:
            return Reply(ok=False, error=f"reload {path}: {error}")
        fresh = tuple(directory for directory in spec.pythonPath if directory not in old.pythonPath)
        self._reload(fresh)
        self.session.emit(
            Kind.NOTE,
            f"reloaded {path}: {done.describe()}",
            spec=str(path),
            added=list(done.added),
            removed=list(done.removed),
            changed=list(done.changed),
        )
        await self._rewrite_run_file(path)
        return Reply(ok=True, result=done.describe(), state=self._state())

    async def _rewrite_run_file(self, spec: Path) -> None:
        """`run.json` names the new spec and phases; the rest stays."""
        file = anyio.Path(self.session.out / RUN_FILE)
        with contextlib.suppress(FileNotFoundError):
            about = RunFile.from_json(await file.read_text())
            await file.write_text(replace(about, test=Subject.of(self.session, spec)).to_json())

    async def _inject(self, arg: str, chunk: Callable[[str], None] | None = None) -> Reply:
        """A file's `test(vms)`, read from where it is, not from the store.

        Imported fresh each time, so an edit is picked up by sending it
        again. Its outcome is the reply; the run's verdict is untouched.
        """
        output = _Tee(chunk)
        try:
            test = load_phase(Path(arg).expanduser().resolve())
            vms = self.session.vms
            if vms is None:
                return Reply.refuse("no guests are up yet")
            with self.session._capture(f"inject:{Path(arg).name}", output):
                await test(vms)
        except Exception:  # noqa: BLE001 -- the injected code's failure is the reply
            return Reply(ok=False, output=output.getvalue(), error=traceback.format_exc())
        return Reply(ok=True, output=output.getvalue())

    async def _pytest(self, arg: str, chunk: Callable[[str], None] | None = None) -> Reply:
        """pytest from the working tree against the paused guests.

        What `inject` is for a script: the loop for a pytest phase is
        editing a test and sending it again, against guests a long setup
        already built. `arg` is `PATH [PYTEST ARGS...]`, shell-quoted. The
        cases are events marked `by_hand`, and the run's verdict and
        junit.xml leave them out.
        """
        path, *args = shlex.split(arg)
        tests = Path(path).expanduser().resolve()
        if not tests.exists():
            return Reply.refuse(f"no tests at {tests}")
        if self.session.vms is None:
            return Reply.refuse("no guests are up")
        name = f"pytest:{tests.name}"
        spec = PytestSpec(tests=tests, args=args)
        try:
            summary = await self.session._pytest(name, spec, self.session.vms, by_hand=True, on_case=chunk)
        except CasesFailed as error:
            return Reply(ok=False, result="failed", error=str(error))
        except Exception:  # noqa: BLE001 -- the tests' failure to load is the reply
            return self._record(name, Reply(ok=False, error=traceback.format_exc()))
        return Reply(ok=True, result=summary)

    async def _run(self, name: str) -> Reply:
        phase = next((p for p in self.session.spec.phases if p.name == name), None)
        if phase is None:
            return Reply.refuse(f"no phase {name!r}")
        try:
            state = await self.session.run(phase)
        except IllegalMove as error:
            return Reply.refuse(f"{name}: {error}")
        return Reply(
            ok=state in DONE,
            result=str(state),
            error=self.session.errors.get(name),
            state=self._state(),
        )

    def _state(self) -> dict[str, str]:
        return {name: str(state) for name, state in self.session.state.items()}

    # ── what `vivarium run --interactive` calls, in the same process ─────

    async def execute(self, source: str) -> Reply:
        """`exec`, from the REPL rather than the socket."""
        self._bind_guests()
        return self._record("exec", await self.console.execute(source))

    async def run_phase(self, name: str) -> str:
        """Run one declared phase; its state. Called from REPL code, which
        runs while the drive is paused."""
        reply = await self._run(name)
        if reply.error:
            print(reply.error)  # noqa: T201 -- the REPL's own output
        return reply.result or ""

    def resume(self) -> None:
        """Let the remaining phases run, once the current input returns."""
        if self._resume is not None:
            self._resume.set()


# ── the client ──────────────────────────────────────────────────────


async def watch(socket: Path) -> AsyncIterator[dict[str, str]]:
    """The run's channel events, from its control socket, until it ends.

    Raises `WatchRefused` when the run serves no `watch`: an older runner,
    or a run with no feed."""
    with reachable(socket) as name:
        connected = await anyio.connect_unix(name)
    async with connected as stream:
        await stream.send(Request(Op.WATCH).encode())
        buffer = b""
        while True:
            try:
                buffer += await stream.receive()
            except (anyio.EndOfStream, anyio.BrokenResourceError):
                return
            *lines, buffer = buffer.split(b"\n")
            for raw in lines:
                item = json.loads(raw)
                if "ok" in item:
                    raise WatchRefused(str(item.get("error")))
                yield item


class WatchRefused(Exception):
    """The run answered `watch` with a reply, not a stream."""


async def request(
    socket: Path,
    op: Op,
    arg: str = "",
    reload: tuple[Path, ...] = (),
    chunk: Callable[[str], None] | None = None,
) -> Reply:
    """One request, one reply. What `vivarium ctl` and a test both use.

    With `chunk`, an `exec`, `inject` or `pytest` hands each piece of
    output to it as the run sends it; the reply still holds all of it."""
    with reachable(socket) as name:
        connected = await anyio.connect_unix(name)
    asked = Request(op, arg, reload, stream=chunk is not None and op in STREAMS)
    async with connected as stream:
        await stream.send(asked.encode())
        buffer = b""
        while True:
            try:
                buffer += await stream.receive()
            except (anyio.EndOfStream, anyio.BrokenResourceError):
                return Reply(ok=False, error="the run closed the connection without a reply")
            *lines, buffer = buffer.split(b"\n")
            for raw in lines:
                piece = json.loads(raw)
                if "chunk" in piece:
                    if chunk is not None:
                        chunk(str(piece["chunk"]))
                    continue
                return Reply.decode(raw)
