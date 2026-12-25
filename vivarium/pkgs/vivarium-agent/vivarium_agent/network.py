"""The guest's devices, addresses and names, from the kernel and the resolver.

No netlink library: pyroute2 costs 185 ms of CPU to import, and a dinix
guest boots in 400 ms.
"""

from __future__ import annotations

import ipaddress
import socket
from pathlib import Path

import anyio
import psutil

from .channel import AddressInfo, DeviceInfo

IF_INET6 = Path("/proc/net/if_inet6")
"""Every IPv6 address with its flags, which psutil does not give."""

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
