"""Which krun and UML guests answer a flush without the host's disk.

A seccomp filter answers the flushes of the guest's process, and the kernel
counts the filters of each thread. No time is measured: a flush is slow only while
the host's disk is busy.
"""

from __future__ import annotations

from pathlib import Path

from vivarium_runner import Machine, Machines

FILTERED = {"plain": True, "measured": False, "keeps": False}


def filters(status: Path) -> int:
    """How many seccomp filters the thread of *status* has. A process inherits its parent's: a Nix build has one."""
    fields = dict(line.split(":\t", 1) for line in status.read_text().splitlines() if ":\t" in line)
    return int(fields["Seccomp_filters"])


def added(vm: Machine) -> list[int]:
    """For each thread of *vm*'s process on the host, the filters it has beyond this run's own."""
    own = filters(Path("/proc/self/status"))
    return [filters(status) - own for status in Path(f"/proc/{vm.guest_pid()}/task").glob("*/status")]


async def test(vms: Machines) -> None:
    for name, wanted in FILTERED.items():
        vm = vms[name]
        # Each kind of flush succeeds, with the filter and without.
        for place in ("/var/lib", "/artifacts"):
            await vm.succeed(f"dd if=/dev/zero of={place}/flushed bs=4k count=4 conv=fsync status=none")
        await vm.succeed("sync && sync -d /var/lib/flushed && sync -f /var/lib/flushed")
        threads = added(vm)
        if len(threads) < 2 or set(threads) != {int(wanted)}:
            raise AssertionError(f"{name}: wanted {int(wanted)} filters more on each thread, got {threads}")
        print(f"[test] {name}: {'no' if wanted else 'every'} flush reaches the host's disk ({len(threads)} threads)")
