"""The dataplane: VLANs, routing between them, and the way out.

Each device leases an address in its VLAN from edge. A device reaches
one in the other VLAN only through edge. Each fetches a page from a
server on the host's loopback, which the lab reaches as the uplink's
gateway 10.0.2.2: through edge's NAT, the `wan` cable and the gateway.
"""

from __future__ import annotations

import anyio
from anyio.abc import SocketStream
from routeros_lab import Device, devices, field, received, vlan_network
from vivarium_runner import Machine, Machines

HOST = "10.0.2.2"
"""The host's loopback, as the lab reaches it through the gateway."""


async def lan_lease(vm: Machine, prefix: str) -> str | None:
    out = (await vm.succeed("/ip dhcp-client print terse where interface=lan")).stdout
    for line in out.splitlines():
        address = field(line, "address")
        if field(line, "status") == "bound" and address is not None and address.startswith(prefix):
            return address.partition("/")[0]
    return None


async def pings(vm: Machine, target: str) -> bool | None:
    """True once *vm* gets a reply from *target*; None until then."""
    return True if received((await vm.succeed(f"/ping {target} count=3")).stdout) > 0 else None


async def serve(stream: SocketStream) -> None:
    async with stream:
        request = await stream.receive(4096)
        path = request.split(b" ", 2)[1].decode() if request.count(b" ") >= 2 else "/"
        body = f"hello {path.lstrip('/')}\n".encode()
        head = f"HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n\r\n"
        await stream.send(head.encode() + body)


async def test(vms: Machines) -> None:
    lab = [(device, device.vlan) for device in devices(vms) if device.vlan is not None]
    leases: dict[str, str] = {}

    async def leased(device: Device, vlan: int) -> None:
        vm = vms[device.name]
        prefix = vlan_network(vms, vlan)
        leases[device.name] = await vm.until(f"{vm.name}'s lease in VLAN {vlan}", lambda: lan_lease(vm, prefix))
        vm.say(f"leased {leases[device.name]} in VLAN {vlan}")

    async with anyio.create_task_group() as group:
        for device, vlan in lab:
            group.start_soon(leased, device, vlan)

    (first, first_vlan), *others = lab
    vm = vms[first.name]
    for other, vlan in others:
        target = leases[other.name]
        await vm.until(f"{first.name} pings {other.name}", lambda target=target: pings(vm, target))
        how = "in its VLAN" if vlan == first_vlan else "through edge"
        vm.say(f"reaches {other.name} at {target} {how}")

    listener = await anyio.create_tcp_listener(local_host="127.0.0.1")
    port = listener.extra(anyio.abc.SocketAttribute.local_port)

    async def accept() -> None:
        await listener.serve(serve)

    async with listener, anyio.create_task_group() as group:
        group.start_soon(accept)
        for device, _ in lab:
            vm = vms[device.name]
            out = (
                await vm.succeed(f"/tool fetch url=http://{HOST}:{port}/{device.name} output=user", timeout=60)
            ).stdout
            if f"hello {device.name}" not in out:
                raise AssertionError(f"{vm.name}: the host's page through edge and the gateway:\n{out}")
            vm.say(f"fetched a page from the host at {HOST}:{port}, through edge's NAT and the gateway")
        group.cancel_scope.cancel()
