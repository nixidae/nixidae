"""``vm.proc``: the guest's processes, and how busy they keep it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, TypedDict

from .answer import answer

if TYPE_CHECKING:
    import signal

    from vivarium_agent.channel import ProcessInfo

    from ..machine import Machine

ANSWER: Final = 60
"""Seconds for one round trip to the agent."""


class Stall(TypedDict):
    """How long processes waited for a resource: percent of the last 10, 60 and 300 s, and microseconds since boot."""

    avg10: float
    avg60: float
    avg300: float
    total: int


class Pressure(TypedDict):
    """The kernel's pressure figures for one resource.

    *some* is the time in which at least one process waited, and *full* the time in which every one did.
    """

    some: Stall
    full: Stall


def _pressure(text: str) -> Pressure:
    stalls: dict[str, Stall] = {}
    for line in text.splitlines():
        kind, *fields = line.split()
        values = dict(field.split("=", 1) for field in fields)
        stalls[kind] = Stall(
            avg10=float(values["avg10"]),
            avg60=float(values["avg60"]),
            avg300=float(values["avg300"]),
            total=int(values["total"]),
        )
    return Pressure(some=stalls["some"], full=stalls["full"])


@dataclass(frozen=True, slots=True)
class Proc:
    """A guest's processes, seen as root: ``vm.proc``.

    A unit's are better reached through ``vm.units``: ``main_pid``, ``kill``, ``stop``.
    """

    vm: Machine

    async def find(
        self, name: str | None = None, *, command: str | None = None, parent: int | None = None
    ) -> list[ProcessInfo]:
        """The processes, by pid: all of them, or those that match every argument given.

        *name* is the whole name, as ``pgrep -x``; the kernel keeps 15 characters of it. *command* is a part of the
        command line, and *parent* the parent's pid.
        """
        return [
            one
            for one in await self.vm.ask("processes", lambda agent: agent.processes(), ANSWER)
            if (name is None or one["name"] == name)
            and (command is None or command in one["cmdline"])
            and (parent is None or one["ppid"] == parent)
        ]

    async def count(self, pattern: str) -> int:
        """How many processes have *pattern* in their name or command line.

        Both: a script's name is its interpreter's, and the script is in the command. For a proof that the thing under
        test left nothing running.
        """
        return sum(1 for one in await self.find() if pattern in one["name"] or pattern in one["cmdline"])

    async def alive(self, pid: int) -> bool:
        """Whether *pid* is there and has not exited: a zombie, which waits for its parent, is not alive."""
        return await self.vm.ask(f"alive {pid}", lambda agent: agent.process_alive(pid), ANSWER)

    async def wait_gone(self, pid: int, timeout: float = 120) -> None:
        """Wait until *pid* is not :meth:`alive`."""

        async def gone() -> bool | None:
            return None if await self.alive(pid) else True

        await self.vm.until(f"process {pid} to end", gone, timeout, poll=0.2)

    async def signal(self, pid: int, signum: signal.Signals) -> None:
        """Send *signum* to *pid*; raises when there is no such process."""
        await answer(self.vm, f"signal {pid} {signum.name}", lambda agent: agent.signal_process(pid, signum), ANSWER)

    async def environment(self, pid: int) -> dict[str, str]:
        """The environment *pid* started with."""
        return await answer(self.vm, f"environment {pid}", lambda agent: agent.process_environment(pid), ANSWER)

    async def program(self, pid: int) -> str:
        """The file *pid* executes, as ``readlink /proc/PID/exe``."""
        return await answer(self.vm, f"program {pid}", lambda agent: agent.process_program(pid), ANSWER)

    async def cpus(self) -> int:
        """How many processors the kernel runs. A container guest answers with its host's."""
        lines = (await self.vm.files.read_text("/proc/stat")).splitlines()
        return sum(1 for line in lines if line.startswith("cpu") and line[3].isdigit())

    async def pressure(self, resource: Literal["cpu", "io", "memory"]) -> Pressure:
        """How long processes wait for *resource*, from ``/proc/pressure``. A container guest answers with its host's."""
        return _pressure(await self.vm.files.read_text(f"/proc/pressure/{resource}"))
