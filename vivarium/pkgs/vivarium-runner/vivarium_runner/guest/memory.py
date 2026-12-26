"""``vm.memory``: the guest's memory, and what it costs the host."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from ..backends import BackendError
from ..backends.host import memory_bytes
from ..capability import ControlError
from ..errors import MachineError

if TYPE_CHECKING:
    from ..machine import Machine

ANSWER: Final = 60
"""Seconds for one round trip to the agent."""


def _numbers(text: str) -> dict[str, int]:
    """The first number of each line by its name: ``/proc/meminfo``'s ``MemFree: 5 kB``, ``/proc/vmstat``'s ``oom_kill 0``."""
    values: dict[str, int] = {}
    for line in text.splitlines():
        match line.split():
            case [name, number, *_] if number.isdigit():
                values[name.removesuffix(":")] = int(number)
    return values


@dataclass(frozen=True, slots=True)
class Memory:
    """A guest's memory: ``vm.memory``.

    :meth:`host_kib`, :meth:`shrink` and :meth:`grow` work from the host, so a guest with no agent has them too.
    """

    vm: Machine

    async def info(self) -> dict[str, int]:
        """``/proc/meminfo``, in kibibytes.

        The way to see what :meth:`shrink` achieved: the balloon holds its
        pages as ordinary allocations, so ``MemFree`` falls by what it
        took and ``MemTotal`` does not move.
        """
        return _numbers(await self.vm.files.read_text("/proc/meminfo"))

    async def counters(self) -> dict[str, int]:
        """``/proc/vmstat``: what the kernel counted since boot, such as ``oom_kill`` and ``pswpout``, in events or pages."""
        return _numbers(await self.vm.files.read_text("/proc/vmstat"))

    def host_kib(self) -> int:
        """Kibibytes of host memory this guest's RAM costs right now.

        Each backend counts its own way (``Backend.host_memory_kib``). Under
        UML and QEMU a guest's memory is one sparse file, so the host pays
        for the blocks that file has allocated and nothing else. A krun or
        container guest costs what its processes map. A guest starts near
        zero however large its memory is, grows
        towards it as it touches pages, and falls again as it reports the
        pages it has freed.

        The measurement no guest-side number gives: the guest's own
        ``MemFree`` counts a page it has freed, and the host may still be
        paying for that page.
        """
        pid = self.vm.guest_pid()
        try:
            return self.vm.backend.host_memory_kib(self.vm.spec, pid)
        except BackendError as error:
            raise MachineError(f"[{self.vm.name}] {error}") from error

    async def drop_caches(self) -> None:
        """Free the guest's page cache.

        Worth far more here than on a real machine, and worth it before
        every :meth:`shrink`.  The guest's cache of the store is a second
        copy of pages the host already holds, and a miss on it is a host
        ``read()`` that hits the host's own cache -- measured at 1.3-1.5
        GB/s against 5.1-6.5 GB/s for a hit, so dropping it costs a memcpy
        and not a disk read.
        """
        await self.vm.ask("drop_caches", lambda agent: agent.drop_caches(3), ANSWER)

    async def shrink(self, amount: str) -> None:
        """Take *amount* of memory away from this guest.

        ``amount`` is written the way ``vivarium.memory`` is: ``"256M"``.

        A balloon, so **the pages come from what is already free**, and
        how much it gets is worth measuring rather than assuming --
        :meth:`info` is where it shows, as ``MemFree`` falling. A guest
        holding a page cache gives up almost nothing until
        :meth:`drop_caches` has run.

        UML and QEMU guests take it (:attr:`can_resize`), each with its own
        limit. UML's console allocates ``GFP_ATOMIC``, which cannot reclaim, and
        stops at the first page it cannot get while still reporting
        success. QEMU's balloon asks the guest, which will reclaim to
        answer and takes its time about it.

        Not the way to make the *host* stop paying: free page reporting
        already does that, within seconds and without being asked. This is
        for squeezing a guest on purpose.
        """
        await self._balloon(-memory_bytes(amount))

    async def grow(self, amount: str) -> None:
        """Give this guest back up to *amount* of what :meth:`shrink` took.

        Never past the memory it booted with. Both backends clamp there
        rather than failing.
        """
        await self._balloon(memory_bytes(amount))

    @property
    def can_resize(self) -> bool:
        """Whether :meth:`shrink` and :meth:`grow` work on this guest.

        UML and QEMU have a control channel for it; krun and a container
        do not.
        """
        return self.vm.controls.balloon is not None

    async def _balloon(self, delta: int) -> None:
        balloon = self.vm.controls.balloon
        if balloon is None:
            raise MachineError(f"[{self.vm.name}] has no control channel for its memory, so it cannot be resized")
        with self.vm.recorder.waiting(self.vm.name, f"balloon {delta // 1024 // 1024}M"):
            try:
                await balloon.balloon(delta)
            except ControlError as error:
                raise MachineError(f"[{self.vm.name}] {error}") from error
