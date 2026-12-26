"""The guest's devices, addresses and names, from the kernel and the resolver.

No netlink library: pyroute2 costs 185 ms of CPU to import, and a dinix
guest boots in 400 ms.
"""

from __future__ import annotations

import contextlib
import ipaddress
import socket
import time
from pathlib import Path

import anyio
import psutil

from .channel import AddressInfo, DeviceInfo, UnixSocketInfo

IF_INET6 = Path("/proc/net/if_inet6")
"""Every IPv6 address with its flags, which psutil does not give."""

UNIX_SOCKETS = Path("/proc/net/unix")
"""Every Unix socket with its flags and inode. psutil gives neither, and so no way to tell a listener."""

_ACCEPTS = 0x10000
"""``__SO_ACCEPTCON``: the socket listens."""

_DATAGRAM = 64 * 1024
"""The most one ``recv`` takes: no datagram is larger."""

_TENTATIVE = 0x40
"""``IFA_F_TENTATIVE``: duplicate address detection has not passed it yet."""


def ipv6_addresses(table: str) -> list[tuple[str, AddressInfo]]:
    """The device and address of each line of :data:`IF_INET6`."""
    found: list[tuple[str, AddressInfo]] = []
    for line in table.splitlines():
        raw, _index, prefix, _scope, flags, device = line.split()
        address = str(ipaddress.IPv6Address(int(raw, 16)))
        found.append(
            (
                device,
                {
                    "address": address,
                    "prefix": int(prefix, 16),
                    "family": 6,
                    "tentative": bool(int(flags, 16) & _TENTATIVE),
                },
            )
        )
    return found


def devices(table: Path) -> tuple[DeviceInfo, ...]:
    """Every network device, with its addresses: IPv4 first, then what *table*, `IF_INET6`, lists."""
    # Absent on a kernel with no IPv6.
    ipv6 = ipv6_addresses(table.read_text()) if table.exists() else []
    named = psutil.net_if_addrs()
    found: list[DeviceInfo] = []
    for name, stats in sorted(psutil.net_if_stats().items()):
        mac = ""
        addresses: list[AddressInfo] = []
        for one in named.get(name, []):
            if one.family == socket.AF_INET:
                prefix = ipaddress.IPv4Network(f"0.0.0.0/{one.netmask}").prefixlen
                addresses.append({"address": one.address, "prefix": prefix, "family": 4, "tentative": False})
            elif one.family == socket.AF_PACKET:
                mac = one.address
        addresses += [address for device, address in ipv6 if device == name]
        flags = stats.flags.split(",")
        found.append(
            {
                "name": name,
                "mac": mac,
                "mtu": stats.mtu,
                "up": "up" in flags,
                "carrier": "running" in flags,
                "addresses": tuple(addresses),
            }
        )
    return tuple(found)


def connections(port: int) -> int:
    """How many TCP connections to the guest's own *port* are established."""
    return sum(
        1
        for one in psutil.net_connections("tcp")
        if one.status == psutil.CONN_ESTABLISHED and one.laddr and one.laddr.port == port
    )


def unix_sockets(path: str) -> tuple[UnixSocketInfo, ...]:
    """The Unix sockets named *path*, the listener and each accepted connection, with who holds each."""
    holders: dict[str, list[int]] = {}
    listening: dict[str, bool] = {}
    for line in UNIX_SOCKETS.read_text().splitlines()[1:]:
        # Num RefCount Protocol Flags Type St Inode Path, and no path for a socket with no name.
        _, _, _, flags, _, _, inode, *name = line.split(maxsplit=7)
        if name == [path]:
            listening[inode] = bool(int(flags, 16) & _ACCEPTS)
            holders[inode] = []
    for pid in sorted(psutil.pids()):
        # A process or a descriptor that ends while it is read holds nothing.
        with contextlib.suppress(OSError):
            for descriptor in Path(f"/proc/{pid}/fd").iterdir():
                with contextlib.suppress(OSError):
                    inode = str(descriptor.readlink()).removeprefix("socket:[").removesuffix("]")
                    if inode in holders and pid not in holders[inode]:
                        holders[inode].append(pid)
    return tuple({"listening": listening[inode], "pids": tuple(pids)} for inode, pids in holders.items())


def exchange(address: str, port: int, data: bytes, *, udp: bool, device: str | None, timeout: float) -> bytes:
    """Send *data* to *address* and return what comes back: over TCP all until the peer closes, over UDP one datagram."""
    kind = socket.SOCK_DGRAM if udp else socket.SOCK_STREAM
    family, _, _, _, where = socket.getaddrinfo(address, port, type=kind)[0]
    deadline = time.monotonic() + timeout
    with socket.socket(family, kind) as sock:
        if device is not None:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode())
        sock.settimeout(timeout)
        sock.connect(where)
        if data or udp:
            sock.sendall(data)
        if udp:
            return sock.recv(_DATAGRAM)
        received = b""
        with contextlib.suppress(TimeoutError):
            while (left := deadline - time.monotonic()) > 0:
                sock.settimeout(left)
                piece = sock.recv(_DATAGRAM)
                if not piece:
                    return received
                received += piece
    raise TimeoutError(f"{address}:{port} did not close within {timeout:g}s; it sent {received!r}")


async def lookup(name: str) -> tuple[str, ...]:
    """The addresses the guest's resolver gives *name*, each once; none when it knows none."""
    try:
        rows = await anyio.getaddrinfo(name, None, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        if error.errno in (socket.EAI_NONAME, socket.EAI_NODATA):
            return ()
        # `args` cross the channel; a gaierror's own type does not say it is the guest's.
        raise OSError(error.errno, error.strerror) from None
    return tuple(dict.fromkeys(row[4][0] for row in rows))
