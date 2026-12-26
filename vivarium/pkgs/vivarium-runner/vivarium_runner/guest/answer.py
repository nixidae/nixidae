"""One call on the agent whose refusal is the guest kernel's: how every group asks it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..errors import MachineError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from vivarium_agent.channel import AgentRpc

    from ..machine import Machine


async def answer[T](vm: Machine, what: str, call: Callable[[AgentRpc], Awaitable[T]], timeout: float) -> T:
    """:meth:`Machine.ask <vivarium_runner.Machine.ask>`, with an :exc:`OSError` of the guest as a :exc:`MachineError`."""
    try:
        return await vm.ask(what, call, timeout)
    except OSError as error:
        # `args`: rpyc rebuilds an OSError without its errno and text.
        why = error.args[1] if len(error.args) > 1 else type(error).__name__
        raise MachineError(f"[{vm.name}] {what}: {why}") from None
