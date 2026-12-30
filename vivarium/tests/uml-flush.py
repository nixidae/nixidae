"""Whether a UML guest's flushes reach the host's disk, counted on the host.

The guest's own counter in `/sys/block/ubda/stat` proves nothing: it counts a flush that the driver answers and never
carries out (nixidae/nixidae#2471). Nor does the trace prove that a flush stayed away: strace also writes down calls
that a seccomp filter answers.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from vivarium_runner import Machine, Machines
from vivarium_runner.container import FLUSH_CALLS

WRITES = 20
PLACES = ("/var/lib", "/artifacts")


def flushes(trace: Path) -> Counter[str]:
    """The host's flushes in *trace*, by the name of the file each one was for."""
    called = [line for line in trace.read_text().splitlines() if any(f"{call}(" in line for call in FLUSH_CALLS)]
    return Counter(line.partition("<")[2].partition(">")[0].rpartition("/")[2] or "everything" for line in called)


async def synced_writes(vm: Machine, trace: Path, place: str) -> Counter[str]:
    """What the host flushes while *vm* makes `WRITES` synced writes under *place*."""
    before = flushes(trace)
    await vm.succeed(f"dd if=/dev/zero of={place}/synced bs=4k count={WRITES} oflag=dsync status=none")
    return flushes(trace) - before


async def guest_calls_are_its_own(vm: Machine) -> None:
    """The host's filter answers 0 to any flush, so a guest call that meets it does not fail."""
    await vm.succeed("sync && sync --data /etc/hostname && sync --file-system /var/lib")
    said = await vm.fail("sync /dev/null")
    print(f"[test] {vm.name}: a flush of /dev/null fails: {said}")


async def test(vms: Machines) -> None:
    for name in ("plain", "measured", "keeps", "ptraced"):
        await guest_calls_are_its_own(vms[name])

    for name, places in {"measured": PLACES, "keeps": (*PLACES, "/var/lib/probe")}.items():
        for place in places:
            seen = await synced_writes(vms[name], vms.artifacts / name / "host-flushes", place)
            print(f"[test] {name}: {WRITES} synced writes in {place}: the host flushed {dict(seen)}")
            if max(seen.values(), default=0) < WRITES:
                raise AssertionError(f"{name}: {WRITES} synced writes in {place} gave the host {seen}")
