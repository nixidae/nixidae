"""Does each guest see only its own closure, and can it still add paths?

Each guest's system is on the host, since the run built both, but only
in its own guest's store. So each guest must see its own system and not
the other's: the other's exists on the host, which is what makes its
absence mean something. Then a guest adds a path and Nix accepts it.

Last, each guest takes the others' closures while it runs, as a switch
to a configuration built after boot does: the files arrive, not empty
mount points, and Nix in the guest holds the paths valid.

And virtiofsd, which serves a QEMU guest its files, sees nothing of the host
but the directory it serves.
"""

from __future__ import annotations

import os
from pathlib import Path

from vivarium_runner import Machines


def _below(pid: int) -> dict[int, str]:
    """Every process below *pid*, by its `comm`, with the ones that only wait for a child of the same name left out."""
    parents: dict[int, int] = {}
    names: dict[int, str] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            name, _, rest = (entry / "stat").read_text().partition("(")[2].rpartition(")")
        except OSError:
            continue  # It ended meanwhile.
        names[int(entry.name)] = name
        parents[int(entry.name)] = int(rest.split()[1])
    waiting = {parents[child] for child in parents if names.get(parents[child]) == names[child]}

    def ours(one: int) -> bool:
        while one in parents:
            one = parents[one]
            if one == pid:
                return True
        return False

    return {one: names[one] for one in parents if one not in waiting and ours(one)}


def virtiofsd_is_confined(host_path: Path, qemu_guests: int) -> None:
    servers = [pid for pid, name in _below(os.getpid()).items() if name == "virtiofsd"]
    # One for the store and one for /artifacts.
    assert len(servers) == 2 * qemu_guests, f"{len(servers)} virtiofsd serve {qemu_guests} QEMU guests"
    for pid in servers:
        root = Path(f"/proc/{pid}/root")
        assert host_path.exists() and not (root / host_path.relative_to("/")).exists(), (
            f"virtiofsd {pid} sees the host's {host_path}; its root holds {sorted(os.listdir(root))}"
        )
    print(f"[test] {len(servers)} virtiofsd see nothing of the host but what they serve")


def held_open() -> set[str]:
    """The paths this process, the run's, holds open: the roots a collection on the host finds."""
    found = set()
    for fd in os.listdir("/proc/self/fd"):
        try:
            found.add(os.readlink(f"/proc/self/fd/{fd}"))
        except OSError:
            continue  # The listing's own, closed by now.
    return found


async def test(vms: Machines) -> None:
    virtiofsd_is_confined(vms.artifacts, sum(vm.backend.name == "qemu" for vm in vms.values()))
    systems = {name: await vm.files.resolve("/run/current-system") for name, vm in vms.items()}
    for name, vm in vms.items():
        for other, system in systems.items():
            if other == name:
                assert await vm.files.exists(system), f"{system} is not there"
                continue
            if not Path(system).exists():
                raise AssertionError(f"{other}'s system {system} is not on the host")
            if await vm.files.exists(system):
                raise AssertionError(f"{name} sees {other}'s system {system}")
        count = (await vm.succeed("ls /nix/store | wc -l")).stdout.strip()
        print(f"[test] {name}: {count} store entries; its own system, not the other's")

    for name, vm in vms.items():
        added = (await vm.succeed(f"echo {name} > /tmp/f && nix-store --add /tmp/f")).stdout.strip()
        await vm.succeed(f"nix-store --verify-path {added}")
        print(f"[test] {name} added {added} to its store")

    for name, vm in vms.items():
        for other, peer in vms.items():
            if other == name:
                continue
            system = systems[other]
            await vm.fail(f"nix-store --check-validity {system}")
            # Looked up above and missing then: `add_paths` alone must make it appear (nixidae/nixidae#1585).
            await vm.add_paths([system])
            assert await vm.files.exists(system), f"{system} is not there"
            assert peer.spec.store_paths is not None
            closure = await vm.add_closure(str(peer.spec.store_paths.parent))
            assert await vm.files.exists(f"{system}/init"), f"{system}/init is not there"
            await vm.succeed(f"nix-store --verify-path {system}")
            lost = {system, str(peer.spec.store_paths.parent)} - held_open()
            assert not lost, f"a collection on the host deletes {lost} under {name}"
            print(f"[test] {name} took {other}'s closure while running: {len(closure)} paths")
