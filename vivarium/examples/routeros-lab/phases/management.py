"""Out-of-band management: what a student uses to get in.

Each device's ether1 sits in the `mgmt` VRF with the address topology.nix
names, leased from the gateway. SSH and WinBox listen in that VRF, and
the host reaches both on the device's own ports. The SSH check logs in
as a student would, with the README's password; the WinBox check asks
for what the WinBox loader asks for first.
"""

from __future__ import annotations

import anyio
from routeros_lab import PASSWORD, Device, devices, field
from vivarium_runner import Machine, Machines

LOGIN_TIMEOUT = 120


async def mgmt_lease(vm: Machine, device: Device) -> str | None:
    """ether1's lease, once it is bound in the mgmt VRF with the expected address."""
    out = (await vm.succeed("/ip address print terse where interface=ether1")).stdout
    for line in out.splitlines():
        if field(line, "vrf") == "mgmt" and field(line, "address") == f"{device.mgmt}/24":
            return line
    return None


async def services_in_mgmt(vm: Machine) -> None:
    out = (await vm.succeed("/ip service print terse where name=ssh or name=winbox")).stdout
    lines = [line for line in out.splitlines() if field(line, "name") in {"ssh", "winbox"}]
    if len(lines) != 2 or any(field(line, "vrf") != "mgmt" for line in lines):
        raise AssertionError(f"{vm.name}: SSH and WinBox are not both in the mgmt VRF:\n{out}")


WINBOX_INDEX = b"\x13\x02index" + bytes(8) + b"\x01" + bytes(5)
"""WinBox's first request: the list of files it loads. The host's end of
a forward accepts any connection, so only an answer proves the service.
Measured on 7.24.5: an answer that holds `index`; with the service
disabled, the connection closes."""


async def winbox_answers(vm: Machine) -> bool | None:
    try:
        async with await anyio.connect_tcp("127.0.0.1", host_port(vm, 8291)) as stream:
            await stream.send(WINBOX_INDEX)
            with anyio.fail_after(5):
                return True if b"index" in await stream.receive() else None
    except (OSError, TimeoutError, anyio.EndOfStream, anyio.BrokenResourceError):
        return None


def host_port(vm: Machine, guest: int) -> int:
    [where] = vm.reachable(guest)
    return int(where.rpartition(":")[2])


async def ssh_login(vms: Machines, vm: Machine) -> str | None:
    """The identity SSH prints after a password login from the host, once it answers."""
    port = host_port(vm, 22)
    done = await anyio.run_process(
        [
            vms.settings["sshpass"],
            "-p",
            PASSWORD,
            vms.settings["ssh"],
            # Not the host's ssh_config: a stranger's file may refuse to load.
            "-F",
            "/dev/null",
            "-p",
            str(port),
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            "-o",
            "ConnectTimeout=10",
            "-o",
            "LogLevel=ERROR",
            "admin@127.0.0.1",
            ":put [/system identity get name]",
        ],
        check=False,
    )
    said = done.stdout.decode().strip()
    return said if done.returncode == 0 and said else None


async def check(vms: Machines, device: Device) -> None:
    vm = vms[device.name]
    if vm.uplink_ip != device.mgmt:
        raise AssertionError(f"{vm.name}: vivarium gave {vm.uplink_ip}, topology.nix says {device.mgmt}")
    lease = await vm.until(f"{vm.name}'s ether1 lease in mgmt", lambda: mgmt_lease(vm, device), timeout=90)
    vm.say(f"ether1 holds {field(lease, 'address')} in the mgmt VRF")
    await services_in_mgmt(vm)
    identity = await vm.until(f"SSH into {vm.name}", lambda: ssh_login(vms, vm), timeout=LOGIN_TIMEOUT)
    if identity != device.name:
        raise AssertionError(f"SSH on {vm.name}'s port reached {identity!r}")
    vm.say(f"the host logs in over SSH on port {host_port(vm, 22)} and reaches {identity}")
    await vm.until(f"WinBox on {vm.name}", lambda: winbox_answers(vm), timeout=LOGIN_TIMEOUT)
    vm.say(f"WinBox answers the host on port {host_port(vm, 8291)}")


async def test(vms: Machines) -> None:
    async with anyio.create_task_group() as group:
        for device in devices(vms):
            group.start_soon(check, vms, device)
