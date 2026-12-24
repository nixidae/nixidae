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

import anyio
from vivarium_runner import MachineError, Machines

PARAM = "vivarium.reboot=next"
BACK_WITHIN = 300


async def test(vms: Machines) -> None:
    vm = vms.one
    target = vms.settings["next"]
    boot_id = "cat /proc/sys/kernel/random/boot_id"
    first = (await vm.succeed(boot_id)).stdout.strip()

    await vm.succeed("echo kept > /var/lib/vivarium-reboot")
    await vm.succeed(f"nix-env --profile /nix/var/nix/profiles/system --set {target}")
    await vm.succeed(f"{target}/bin/switch-to-configuration boot")
    spec = json.loads((vms.artifacts / "one" / "bootloader.json").read_text())
    chosen = spec["org.nixos.bootspec.v1"]["toplevel"]
    assert chosen == target, f"the bootloader names {chosen}, not {target}"

    # Detached, so the command returns before the agent goes down.
    await vm.succeed("systemd-run --on-active=1 systemctl reboot")
    with anyio.fail_after(BACK_WITHIN):
        while True:
            await anyio.sleep(2)
            try:
                now = (await vm.succeed(boot_id)).stdout.strip()
            except (MachineError, OSError):
                continue
            if now != first:
                break
    print("[test] the guest came back with a new boot id", flush=True)

    booted = (await vm.succeed("readlink /run/booted-system")).stdout.strip()
    assert booted == target, f"booted {booted}, not {target}"
    cmdline = (await vm.succeed("cat /proc/cmdline")).stdout
    assert PARAM in cmdline.split(), f"{PARAM} is not on {cmdline!r}"
    marker = (await vm.succeed("cat /etc/vivarium-reboot")).stdout.strip()
    assert marker == "next", f"/etc/vivarium-reboot says {marker!r}"
    kept = (await vm.succeed("cat /var/lib/vivarium-reboot")).stdout.strip()
    assert kept == "kept", "the disk did not survive the reboot"
    # The agent answers before the network is up.
    await vms.two.wait_until_succeeds("ping -c 1 -W 5 10.105.0.1")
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
    await vm.succeed(f"cat > /artifacts/bootloader.json <<'EOF'\n{json.dumps(evil)}\nEOF")
    await vm.succeed("systemd-run --on-active=1 systemctl reboot")
    with anyio.fail_after(BACK_WITHIN):
        while True:
            await anyio.sleep(2)
            try:
                await vm.succeed("true")
            except MachineError as error:
                if "bootloader.json" in str(error):
                    break
            except OSError:
                continue
    print("[test] the runner refused to boot a host file the guest named", flush=True)
