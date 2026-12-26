"""``vm.net``: the guest's devices, addresses, routes, ports and names.

Devices and addresses come from the agent. Routes come from ``ip -json`` and
an echo from ``ping``: a netlink library costs each guest more to import than
the programs cost to run (nixidae/nixidae#2044).
"""

from __future__ import annotations

import ipaddress
import json
import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, TypedDict

from ..errors import MachineError
from .answer import answer

if TYPE_CHECKING:
    from collections.abc import Mapping

    from vivarium_agent.channel import AddressInfo, DeviceInfo, HttpAnswer, UnixSocketInfo

    from ..control import CommandResult
    from ..machine import Machine

ANSWER: Final = 60
"""Seconds for one round trip to the agent."""

_NO_WAY: Final = re.compile(
    r"unreachable|not known|bad address|Temporary failure in name resolution|connect: Invalid argument|prohibited"
)
"""How ``ping`` says that nothing can be sent there: no route, a blackhole, no
such host. Its exit code does not tell: a wrong option or device exits 1 or 2
too, as silence does."""

_PING_SENT: Final = re.compile(r"(\d+) packets transmitted, (\d+) (?:packets )?received")
_PING_TIMES: Final = re.compile(r"min/avg/max(?:/mdev)? = ([\d.]+)/([\d.]+)/([\d.]+)")
_PING_TTL: Final = re.compile(r"\bttl=(\d+)")


class Nexthop(TypedDict):
    """One way a route goes."""

    gateway: str | None
    """``None`` for a route whose target is on the device's own link."""
    device: str


class RouteInfo(TypedDict):
    """One route in the guest."""

    target: str
    """A prefix, an address, or ``default``."""
    nexthops: tuple[Nexthop, ...]
    """More than one for a multipath route; none for a ``blackhole`` or ``unreachable`` one."""
    kind: str
    """``unicast``, ``blackhole``, ``unreachable``, ..."""
    protocol: str | None
    """What put it there: ``kernel``, ``static``, ``bgp``, ..."""
    source: str | None
    """The address the guest prefers to send from."""
    metric: int | None
    mtu: int | None
    """The route's own MTU: one set on it, or the path MTU that :meth:`Net.route_to` finds in the kernel's cache."""


class PingInfo(TypedDict):
    """What came back of the echo requests a guest sent."""

    sent: int
    received: int
    shortest_ms: float | None
    """The shortest round trip; this and the next three are ``None`` when nothing came back."""
    average_ms: float | None
    longest_ms: float | None
    ttl: int | None
    """What the last reply had left: a Linux peer sends 64, and each router on the way takes one."""


NOT_SENT: Final[PingInfo] = {
    "sent": 0,
    "received": 0,
    "shortest_ms": None,
    "average_ms": None,
    "longest_ms": None,
    "ttl": None,
}


def ping_command(
    address: str,
    count: int,
    timeout: float,
    interval: float | None = None,
    size: int | None = None,
    device: str | None = None,
    fragment: bool = True,
) -> str:
    """The ``ping`` that does it. An option appears only when asked for: busybox's has no ``-M``."""
    argv = ["ping", "-c", str(count), "-W", f"{timeout:g}"]
    if interval is not None:
        argv += ["-i", f"{interval:g}"]
    if size is not None:
        argv += ["-s", str(size)]
    if device is not None:
        argv += ["-I", device]
    if not fragment:
        argv += ["-M", "do"]
    return shlex.join([*argv, address])


def parse_ping(out: str) -> PingInfo:
    """What a ``ping`` printed: the last reply's TTL and the summary's counts and times."""
    counts = _PING_SENT.search(out)
    if counts is None:
        raise ValueError(f"no summary in ping's output:\n{out}")
    times = _PING_TIMES.search(out)
    ttls = _PING_TTL.findall(out)
    return {
        "sent": int(counts[1]),
        "received": int(counts[2]),
        "shortest_ms": None if times is None else float(times[1]),
        "average_ms": None if times is None else float(times[2]),
        "longest_ms": None if times is None else float(times[3]),
        "ttl": int(ttls[-1]) if ttls else None,
    }


def _gateway(row: dict[str, Any]) -> str | None:
    # `via`: the gateway of another family, such as an IPv6 link-local one of an IPv4 route.
    via = row.get("via")
    found: str | None = via["host"] if via else row.get("gateway")
    return found


def parse_routes(out: str) -> tuple[RouteInfo, ...]:
    """The routes ``ip -json route`` printed. It prints nothing, or ``[ ]``, for none."""
    # iproute2's JSON: its keys differ per route, and `_gateway` and this read the ones they know.
    rows: list[dict[str, Any]] = json.loads(out or "[]")
    found: list[RouteInfo] = []
    for row in rows:
        hops = row.get("nexthops") or ([row] if "dev" in row else [])
        kind = row.get("type", "unicast")
        found.append(
            {
                "target": row["dst"],
                "nexthops": tuple({"gateway": _gateway(hop), "device": hop["dev"]} for hop in hops),
                "kind": kind,
                "protocol": row.get("protocol"),
                "source": row.get("prefsrc"),
                "metric": row.get("metric"),
                "mtu": next((one["mtu"] for one in row.get("metrics", []) if "mtu" in one), None),
            }
        )
    return tuple(found)


def _family(address: str) -> int:
    """4 or 6, as *address* or prefix *address* is written."""
    return ipaddress.ip_interface(address).version


@dataclass(frozen=True, slots=True)
class Net:
    """A guest's own view of its network: ``vm.net``."""

    vm: Machine

    # ── devices and addresses ──────────────────────────────────────

    async def devices(self) -> tuple[DeviceInfo, ...]:
        """Every network device, with its MAC, MTU, state and addresses."""
        return await self.vm.ask("devices", lambda agent: agent.devices(), ANSWER)

    async def device(self, name: str) -> DeviceInfo:
        """The network device *name*; raises when there is none."""
        found = await self.devices()
        for one in found:
            if one["name"] == name:
                return one
        raise MachineError(f"[{self.vm.name}] no device {name!r}; it has: {', '.join(one['name'] for one in found)}")

    async def addresses(self, device: str | None = None, family: int | None = None) -> tuple[AddressInfo, ...]:
        """The addresses of *device*, or of all; of *family* 4 or 6, or of both."""
        devices = await self.devices() if device is None else (await self.device(device),)
        return tuple(
            address for one in devices for address in one["addresses"] if family is None or address["family"] == family
        )

    async def wait_address(self, address: str, device: str | None = None, timeout: float = 120) -> None:
        """Wait until the guest can use *address*, on *device* when one is given.

        An IPv6 address counts once duplicate address detection has passed it.
        """
        wanted = ipaddress.ip_address(address)

        async def usable() -> bool | None:
            for one in await self.devices():
                if device is not None and one["name"] != device:
                    continue
                for found in one["addresses"]:
                    if ipaddress.ip_address(found["address"]) == wanted and not found["tentative"]:
                        return True
            return None

        async def seen() -> str:
            return "\n".join(
                f"{one['name']}: {', '.join(found['address'] for found in one['addresses']) or 'no address'}"
                for one in await self.devices()
            )

        await self.vm.until(f"address {address}", usable, timeout, poll=0.2, evidence=seen)

    # ── routes ─────────────────────────────────────────────────────

    async def _ip(self, what: str, *args: str, family: int = 4) -> CommandResult:
        self.vm.require_agent(what)
        return await self.vm.succeed(shlex.join(["ip", "-json", f"-{family}", "route", *args]))

    async def routes(
        self, target: str | None = None, *, family: int | None = None, table: str | None = None, vrf: str | None = None
    ) -> tuple[RouteInfo, ...]:
        """The routes to exactly *target*, or all; of the main table, or of *table* or *vrf*.

        *target* is a prefix, an address or ``default``. *family* is *target*'s own, else 4.
        """
        if family is None:
            family = 4 if target in (None, "default") else _family(target)
        args = ["show"]
        if table is not None:
            args += ["table", table]
        if vrf is not None:
            args += ["vrf", vrf]
        if target is not None:
            args.append(target)
        return parse_routes((await self._ip("routes", *args, family=family)).stdout)

    async def route_to(self, address: str) -> RouteInfo:
        """The route the guest would send to *address* by; raises when it has none."""
        done = await self._ip("route_to", "get", address, family=_family(address))
        return parse_routes(done.stdout)[0]

    async def set_route(self, target: str, via: str, device: str) -> None:
        """Send *target* through *via* on *device*, in place of the route it has."""
        await self._ip("set_route", "replace", target, "via", via, "dev", device, family=_family(target))

    async def remove_route(self, target: str) -> None:
        """Remove the route to *target*. One that is not there is no error."""
        if await self.routes(target):
            await self._ip("remove_route", "del", target, family=_family(target))

    # ── ports and names ────────────────────────────────────────────

    async def listening(self) -> list[int]:
        """The TCP ports something in the guest listens on."""
        return await self.vm.ask("listening", lambda agent: agent.listening(), ANSWER)

    async def wait_listening(self, port: int, timeout: float = 120) -> None:
        """Wait until something in the guest listens on the TCP *port*."""

        async def open_port() -> bool | None:
            return True if port in await self.listening() else None

        # The kernel gives no event for a socket that starts to listen.
        await self.vm.until(f"port {port} to listen", open_port, timeout, poll=0.1)

    async def connections(self, port: int) -> int:
        """How many TCP connections to the guest's own *port* are open: a server's clients, say."""
        return await self.vm.ask(f"connections {port}", lambda agent: agent.connections(port), ANSWER)

    async def unix_sockets(self, path: str) -> tuple[UnixSocketInfo, ...]:
        """The sockets that have the name *path*: its listener, and the server's end of each connection.

        Each with the processes that hold it. Two hold the listener of a socket unit: systemd, and its service.
        """
        return await self.vm.ask(f"unix_sockets {path}", lambda agent: agent.unix_sockets(path), ANSWER)

    async def lookup(self, name: str) -> tuple[str, ...]:
        """The addresses the guest's own resolver gives *name*; none when it knows none."""
        return await self.vm.ask(f"lookup {name}", lambda agent: agent.lookup(name), ANSWER)

    # ── HTTP and TCP ───────────────────────────────────────────────

    async def http(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        unix: str | None = None,
        roots: str | None = None,
        timeout: float = 10,
    ) -> HttpAnswer:
        """Make one HTTP request from the guest and return the answer, whatever its status.

        A server that does not answer, or whose certificate is not trusted, raises. It follows no redirect and reads no
        proxy variable. *unix* is the path of a Unix socket to ask instead of *url*'s host. *roots* are the PEM
        certificates ``https`` trusts, in place of the guest's own. *timeout* bounds the connect and each read.
        """
        return await answer(
            self.vm,
            f"{method} {url}",
            lambda agent: agent.http(url, method, dict(headers or {}), body, unix, roots, timeout),
            timeout + ANSWER,
        )

    async def wait_http(
        self,
        url: str,
        status: int | None = 200,
        timeout: float = 120,
        *,
        unix: str | None = None,
        roots: str | None = None,
    ) -> HttpAnswer:
        """Wait until *url* answers with *status*, or with any when it is ``None``, and return that answer.

        A unit that is active, or a port that listens, may still be loading.
        """
        last = "nothing yet"

        async def up() -> HttpAnswer | None:
            nonlocal last
            try:
                found = await self.http(url, unix=unix, roots=roots, timeout=5)
            except MachineError as error:
                last = str(error)
                return None
            last = f"status {found['status']}: {found['body'][:500]!r}"
            return found if status is None or found["status"] == status else None

        async def seen() -> str:
            return last

        return await self.vm.until(f"{url} to answer {status or ''}".rstrip(), up, timeout, poll=0.5, evidence=seen)

    async def exchange(
        self,
        address: str,
        port: int,
        data: bytes = b"",
        *,
        udp: bool = False,
        device: str | None = None,
        timeout: float = 10,
    ) -> bytes:
        """Connect to *port* of *address*, send *data*, and return what comes back.

        Over TCP that is all the peer sends until it closes; over UDP it is one datagram. Raises when nothing answers
        within *timeout* seconds. *device* is where it leaves.
        """
        return await answer(
            self.vm,
            f"exchange {'udp' if udp else 'tcp'} {address}:{port}",
            lambda agent: agent.exchange(address, port, data, udp, device, timeout),
            timeout + ANSWER,
        )

    # ── reaching a peer ────────────────────────────────────────────

    async def _ping(self, command: str, within: float) -> CommandResult:
        self.vm.require_agent("ping")
        done = await self.vm.execute(command, timeout=within)
        if not (_PING_SENT.search(done.stdout) or _NO_WAY.search(done.stderr)):
            raise MachineError(f"[{self.vm.name}] {command}: exit {done.returncode}\n{done.stderr}")
        return done

    async def ping(
        self,
        address: str,
        count: int = 2,
        *,
        timeout: float = 5,
        interval: float | None = None,
        size: int | None = None,
        device: str | None = None,
        fragment: bool = True,
        check: bool = True,
    ) -> PingInfo:
        """Send *count* echo requests to *address*, a name or an address; raise when nothing comes back.

        *timeout* is seconds for each reply. *size* is the payload: IPv4 adds 28 bytes to it and IPv6 48. Without
        *fragment* a packet over the path's MTU is an error, not two packets. *device* is the device it leaves by, or
        the guest's own address it comes from. Without *check*, silence is an answer too: 0 received, and 0 sent when
        the guest has no way there.
        """
        command = ping_command(address, count, timeout, interval, size, device, fragment)
        done = await self._ping(command, _within(count, timeout, interval))
        if check and done.returncode != 0:
            raise MachineError(f"[{self.vm.name}] no answer from {address}: {command}\n{done.stdout}\n{done.stderr}")
        return parse_ping(done.stdout) if _PING_SENT.search(done.stdout) else NOT_SENT

    async def answers(
        self,
        address: str,
        *,
        timeout: float = 2,
        size: int | None = None,
        device: str | None = None,
        fragment: bool = True,
    ) -> bool:
        """Whether *address* answers one echo request within *timeout* seconds; the options are :meth:`ping`'s."""
        command = ping_command(address, 1, timeout, size=size, device=device, fragment=fragment)
        return (await self._ping(command, _within(1, timeout))).returncode == 0

    async def wait_answers(
        self,
        address: str,
        timeout: float = 120,
        *,
        size: int | None = None,
        device: str | None = None,
        fragment: bool = True,
    ) -> None:
        """Wait until *address* answers; the options are :meth:`ping`'s."""

        async def up() -> bool | None:
            return True if await self.answers(address, size=size, device=device, fragment=fragment) else None

        await self.vm.until(f"{address} to answer", up, timeout)

    async def wait_silent(self, address: str, timeout: float = 120, *, device: str | None = None) -> None:
        """Wait until *address* does not answer: a link that is cut, a peer that is gone."""

        async def gone() -> bool | None:
            return None if await self.answers(address, device=device) else True

        await self.vm.until(f"{address} to go silent", gone, timeout)


def _within(count: int, timeout: float, interval: float | None = None) -> float:
    """Seconds a ``ping`` may run: every request, the wait for the last reply, and a slow resolver."""
    return count * (interval or 1) + timeout + 30
