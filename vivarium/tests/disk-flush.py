"""Which guests answer a flush without the host's disk.

A seccomp filter answers the flushes of the process that writes for the guest,
and the kernel counts the filters of each thread. No time is measured: a flush
is slow only while the host's disk is busy. A QEMU guest's disks have no
filter but a drive option, which `test_launch.py` holds: here it is the server
of its `/artifacts`.
"""

from __future__ import annotations

from pathlib import Path

import psutil
from vivarium_runner import Machine, Machines

FILTERED = {"plain": True, "keeps": False}
"""Whether each guest has one filter more than `measured`, which asks for every flush."""


def filters(status: Path) -> int:
    """How many seccomp filters the thread of *status* has. A process inherits its parent's: a Nix build has one."""
    fields = dict(line.split(":\t", 1) for line in status.read_text().splitlines() if ":\t" in line)
    return int(fields["Seccomp_filters"])


def writers(vm: Machine, artifacts: Path) -> list[int]:
    """The host's processes that write *vm*'s files: virtiofsd for its *artifacts*, else the guest's own process."""
    share = f"--shared-dir={artifacts}"
    servers = [process.pid for process in psutil.process_iter(["cmdline"]) if share in (process.info["cmdline"] or [])]
    return servers or [vm.guest_pid()]


async def test(vms: Machines) -> None:
    counts: dict[str, list[int]] = {}
    for name in ("measured", *FILTERED):
        vm = vms[name]
        # Each kind of flush succeeds, with the filter and without.
        for place in ("/var/lib", "/artifacts"):
            await vm.succeed(f"dd if=/dev/zero of={place}/flushed bs=4k count=4 conv=fsync status=none")
        await vm.succeed("sync && sync -d /var/lib/flushed && sync -f /var/lib/flushed")
        threads = [task for pid in writers(vm, vms.artifacts / name) for task in Path(f"/proc/{pid}/task").iterdir()]
        counts[name] = [filters(task / "status") for task in threads]
        if len(threads) < 2:
            raise AssertionError(f"{name}: {len(threads)} thread")
    for name, wanted in FILTERED.items():
        if set(counts[name]) != {count + wanted for count in counts["measured"]}:
            raise AssertionError(f"{name}: wanted {int(wanted)} filters more than measured, got {counts}")
        print(f"[test] {name}: {'no' if wanted else 'every'} flush reaches the host's disk ({counts})")
