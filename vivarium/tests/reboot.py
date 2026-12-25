#!/usr/bin/env python3
"""A QEMU guest that reboots comes back on the system its bootloader names.

`next` is the booted system plus a kernel parameter, an initrd file and a
file in /etc. The guest makes it its boot default and reboots itself, as a
host does after `switch-to-configuration boot`. The runner must boot the
new kernel parameters and initrd, on the disk the guest wrote.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from vivarium_runner import MachineError, Machines

PARAM = "vivarium.reboot=next"
BOOT_ID = "/proc/sys/kernel/random/boot_id"


async def test(vms: Machines) -> None:
    vm = vms.one
    target = vms.settings["next"]
    first = await vm.files.read_text(BOOT_ID)

    await vm.files.write_text("/var/lib/vivarium-reboot", "kept\n")
    await vm.succeed(f"nix-env --profile /nix/var/nix/profiles/system --set {target}")
    await vm.succeed(f"{target}/bin/switch-to-configuration boot")
    spec = json.loads((vms.artifacts / "one" / "bootloader.json").read_text())
    chosen = spec["org.nixos.bootspec.v1"]["toplevel"]
    assert chosen == target, f"the bootloader names {chosen}, not {target}"

    await vm.reboot()
    assert await vm.files.read_text(BOOT_ID) != first, "the guest did not boot again"
    print("[test] the guest came back with a new boot id", flush=True)

    booted = await vm.files.read_link("/run/booted-system")
    assert booted == target, f"booted {booted}, not {target}"
    cmdline = await vm.files.read_text("/proc/cmdline")
    assert PARAM in cmdline.split(), f"{PARAM} is not on {cmdline!r}"
    marker = (await vm.files.read_text("/etc/vivarium-reboot")).strip()
    assert marker == "next", f"/etc/vivarium-reboot says {marker!r}"
    kept = (await vm.files.read_text("/var/lib/vivarium-reboot")).strip()
    assert kept == "kept", "the disk did not survive the reboot"
    # The agent answers before the network is up.
    await vms.two.net.wait_answers("10.105.0.1")
    print(f"[test] the guest booted {target}, on its disk and its segment", flush=True)
    await refuses_a_host_file(vms)


async def refuses_a_host_file(vms: Machines) -> None:
    """A bootspec whose initrd is a host file outside the store boots nothing: the guest would read the file."""
    vm = vms.two
    # Not among the artifacts: a sandboxed run keeps those in its output, in the store.
    host_file = Path(tempfile.mkdtemp()) / "host-file"
    host_file.write_text("the guest must not see this")
    evil = json.loads((vms.artifacts / "one" / "bootloader.json").read_text())
    evil["org.nixos.bootspec.v1"]["initrd"] = str(host_file)
    await vm.files.write_text("/artifacts/bootloader.json", json.dumps(evil))
    try:
        await vm.reboot()
    except MachineError as error:
        assert "bootloader.json" in str(error), error
    else:
        raise AssertionError("the guest booted a host file")
    print("[test] the runner refused to boot a host file the guest named", flush=True)
