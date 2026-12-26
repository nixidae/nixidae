"""``vm.units``: systemd's units and their journal."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from vivarium_agent.channel import Verb

from ..errors import MachineError

if TYPE_CHECKING:
    import signal
    from collections.abc import Mapping, Sequence

    from vivarium_agent.channel import UnitInfo

    from ..machine import Machine

ANSWER: Final = 60
"""Seconds for one round trip. The agent gives a program it runs 30 s, so
anything past this is the guest, not systemd."""

_DONE: Final = "done"
"""A systemd job's result when it did what it was to do."""


@dataclass(frozen=True, slots=True)
class Units:
    """A guest's systemd units, over D-Bus: ``vm.units``.

    A name with no unit type is a service, as it is to ``systemctl``. A guest
    whose init is not systemd refuses each call.
    """

    vm: Machine

    async def state(self, unit: str) -> str:
        """ActiveState of *unit* (``active``, ``failed``, ...). One that is not there is ``inactive``."""
        return await self.vm.ask(f"unit_state {unit}", lambda agent: agent.unit_state(unit), ANSWER)

    async def info(self, unit: str) -> dict[str, str]:
        """Every property ``systemctl show`` reports for *unit*."""
        return await self.vm.ask(f"unit_info {unit}", lambda agent: agent.unit_info(unit), ANSWER)

    async def find(self, pattern: str = "*") -> list[UnitInfo]:
        """The loaded units whose name matches *pattern*, as dicts of the ``systemctl list-units`` columns."""
        return await self.vm.ask(f"list_units {pattern}", lambda agent: agent.list_units(pattern), ANSWER)

    async def failed(self) -> list[str]:
        """The names of the units that failed, as ``systemctl --failed``."""
        return [one["name"] for one in await self.find() if one["active"] == "failed"]

    async def wait_no_jobs(self, timeout: float = 120) -> None:
        """Wait until systemd's queue is empty: nothing starts, stops or waits for its turn.

        For after a command that queues jobs and does not wait, such as ``systemctl --no-block`` in a switch.
        """
        with self.vm.waiting("the job queue to empty"):
            left = await self.vm.ask("wait_no_jobs", lambda agent: agent.wait_no_jobs(timeout), timeout + ANSWER)
        if left:
            raise MachineError(f"[{self.vm.name}] after {timeout:.0f}s these units still have a job: {', '.join(left)}")

    async def main_pid(self, unit: str) -> int:
        """``MainPID`` of the service *unit*: 0 while it has no main process."""
        return await self.vm.ask(f"main_pid {unit}", lambda agent: agent.main_pid(unit), ANSWER)

    async def start(self, unit: str, *, wait: float | None = None) -> None:
        """Start *unit*.

        Without *wait*, returns once systemd queued the job, as ``systemctl --no-block``: a unit whose start never
        ends, such as a ``Type=notify`` service that waits for a lease, does not hold the caller. With *wait*, waits up
        to that many seconds for the job to end, as ``systemctl`` does, and raises if it failed.
        """
        await self._job(Verb.START, unit, wait)

    async def stop(self, unit: str, *, wait: float | None = None) -> None:
        """Stop *unit*; *wait* is as for :meth:`start`."""
        await self._job(Verb.STOP, unit, wait)

    async def restart(self, unit: str, *, wait: float | None = None) -> None:
        """Restart *unit*; *wait* is as for :meth:`start`.

        Without *wait* the old process can still serve when this returns: :meth:`main_pid` tells the new process.
        """
        await self._job(Verb.RESTART, unit, wait)

    async def reload(self, unit: str, *, wait: float | None = None) -> None:
        """Reload *unit*, its ``ExecReload=``; *wait* is as for :meth:`start`."""
        await self._job(Verb.RELOAD, unit, wait)

    async def _job(self, verb: Verb, unit: str, wait: float | None) -> None:
        if wait is None:
            await self.vm.ask(f"{verb} {unit}", lambda agent: agent.queue_unit(verb, unit), ANSWER)
            return
        result = await self.vm.ask(
            f"{verb} {unit}, wait", lambda agent: agent.finish_unit(verb, unit, wait), wait + ANSWER
        )
        if result != _DONE:
            raise MachineError(f"[{self.vm.name}] {verb} {unit}: {result}\n{await self.journal(unit)}")

    async def run(
        self,
        unit: str,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        cwd: str | None = None,
        user: str | None = None,
        output: str | None = None,
        timeout: float = 60,
    ) -> None:
        """Run the program *argv* as the transient service *unit*, as ``systemd-run --collect`` does.

        Returns once the program started; :meth:`stop` ends it. No shell reads *argv*, and the guest's ``PATH`` finds
        the program. *output* is a file in the guest that gets stdout and stderr, in place of the journal.
        """
        result = await self.vm.ask(
            f"run_unit {unit}: {' '.join(argv)}",
            lambda agent: agent.run_unit(unit, tuple(argv), dict(env or {}), cwd, user, output, timeout),
            timeout + ANSWER,
        )
        if result != _DONE:
            raise MachineError(f"[{self.vm.name}] run {unit}: {result}\n{await self.journal(unit)}")

    async def kill(self, unit: str, signum: signal.Signals) -> None:
        """Send *signum* to every process of *unit*, as ``systemctl kill``. systemd handles the exit as it would
        any other: a ``Restart=`` policy applies."""
        await self.vm.ask(f"kill_unit {unit} {signum.name}", lambda agent: agent.kill_unit(unit, signum), ANSWER)

    async def daemon_reload(self) -> None:
        """Read every unit file again, as ``systemctl daemon-reload``: after a test writes a drop-in."""
        await self.vm.ask("daemon_reload", lambda agent: agent.daemon_reload(), ANSWER)

    async def wait(self, unit: str, timeout: float = 120) -> None:
        """Wait until *unit* is active, failing fast if it dies first.

        Returns the moment systemd says so. A service whose ``Type`` is not ``notify`` is active before it listens:
        then :meth:`vm.net.wait_listening <vivarium_runner.guest.Net.wait_listening>`.
        """
        with self.vm.waiting(f"unit {unit}"):
            # The agent waits, on systemd's own signals.
            state = await self.vm.ask(
                f"wait_unit {unit}", lambda agent: agent.wait_unit(unit, timeout), timeout + ANSWER
            )
            if state == "active":
                return
            why = "failed" if state == "failed" else f"is {state} after {timeout:.0f}s"
            raise MachineError(f"[{self.vm.name}] unit {unit} {why}:\n{await self.journal(unit)}")

    async def wait_ended(self, unit: str, timeout: float = 120) -> str:
        """Wait until *unit* runs no more, and return how it ended: ``inactive``, or ``failed``.

        A unit that is not there is ``inactive``, as one that :meth:`run` started is once it exits.
        """
        with self.vm.waiting(f"unit {unit} to end"):
            state = await self.vm.ask(
                f"wait_ended {unit}", lambda agent: agent.wait_unit_ended(unit, timeout), timeout + ANSWER
            )
        if state not in ("inactive", "failed"):
            raise MachineError(
                f"[{self.vm.name}] unit {unit} is {state} after {timeout:.0f}s:\n{await self.journal(unit)}"
            )
        return state

    async def journal(self, unit: str | None = None, lines: int = 50) -> str:
        """Tail of the guest's journal, optionally of one unit: for a person to read. :meth:`messages` is for a test."""
        return await self.vm.ask(f"journal {unit or 'all'}", lambda agent: agent.journal(unit, lines), ANSWER)

    async def messages(
        self,
        unit: str | None = None,
        pattern: str | None = None,
        *,
        since: float | None = None,
        invocation: str | None = None,
    ) -> list[str]:
        """The messages in the guest's journal, oldest first: of *unit*, or of all of them.

        *pattern* keeps those the regular expression is found in. *since* is a Unix time on the guest's clock.
        *invocation* is one run of the unit: its ``InvocationID`` from :meth:`info`.
        """
        return list(
            await self.vm.ask(
                f"messages {unit or 'all'}", lambda agent: agent.messages(unit, pattern, since, invocation), ANSWER
            )
        )

    async def wait_message(
        self, unit: str | None, pattern: str, *, since: float | None = None, timeout: float = 120
    ) -> str:
        """Wait until the journal has a message as :meth:`messages` selects one, and return the first."""
        with self.vm.waiting(f"message {pattern!r} of {unit or 'any unit'}"):
            found = await self.vm.ask(
                f"wait_message {unit or 'all'}",
                lambda agent: agent.wait_message(unit, pattern, since, timeout),
                timeout + ANSWER,
            )
        if found is None:
            raise MachineError(
                f"[{self.vm.name}] no message {pattern!r} of {unit or 'any unit'} after {timeout:.0f}s:\n"
                f"{await self.journal(unit)}"
            )
        return found
