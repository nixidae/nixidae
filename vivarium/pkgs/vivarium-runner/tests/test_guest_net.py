"""`vm.net`: what it makes of `ip -json` and `ping`, on a machine with no guest.

The texts are iproute2's and iputils' own, from a network namespace; busybox's
`ping` where it says so.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping

import anyio
import pytest
from vivarium_agent.channel import AddressInfo, DeviceInfo
from vivarium_runner import Machine, MachineError, report
from vivarium_runner.control import CommandResult
from vivarium_runner.guest import net

ROUTES = """[{"dst":"default","gateway":"10.1.0.254","dev":"lan0","flags":[]},\
{"dst":"10.1.0.0/24","dev":"lan0","protocol":"kernel","scope":"link","prefsrc":"10.1.0.1","flags":[]},\
{"dst":"10.7.0.0/24","via":{"family":"inet6","host":"fe80::1"},"dev":"lan0","flags":[]},\
{"type":"blackhole","dst":"10.8.0.0/24","flags":[]},\
{"dst":"10.9.0.0/24","protocol":"bgp","metric":20,"flags":[],"nexthops":[\
{"gateway":"10.1.0.2","dev":"lan0","weight":1,"flags":[]},{"gateway":"10.2.0.2","dev":"lan1","weight":1,"flags":[]}]}]"""

CACHED = """[{"dst":"10.9.0.1","gateway":"10.1.0.2","dev":"lan0","prefsrc":"10.1.0.1","flags":[],"uid":0,\
"cache":[],"metrics":[{"mtu":1400}]}]"""

ANSWERED = """PING 127.0.0.1 (127.0.0.1) 56(84) bytes of data.
64 bytes from 127.0.0.1: icmp_seq=1 ttl=64 time=0.019 ms
64 bytes from 127.0.0.1: icmp_seq=2 ttl=64 time=0.025 ms

--- 127.0.0.1 ping statistics ---
2 packets transmitted, 2 received, 0% packet loss, time 202ms
rtt min/avg/max/mdev = 0.019/0.022/0.025/0.003 ms"""
BUSYBOX = """--- 127.0.0.1 ping statistics ---
2 packets transmitted, 2 packets received, 0% packet loss
round-trip min/avg/max = 0.020/0.031/0.042 ms"""
SILENT = """PING 10.1.0.77 (10.1.0.77) 56(84) bytes of data.

--- 10.1.0.77 ping statistics ---
1 packets transmitted, 0 received, 100% packet loss, time 0ms"""


class Scripted(Machine):
    """A machine that answers every command and `devices` call with the next of a list; the last repeats."""

    def __init__(self, *answers: CommandResult, devices: list[tuple[DeviceInfo, ...]] | None = None) -> None:
        self.answers = list(answers)
        self.commands: list[str] = []
        self.listed = devices or []
        self.recorder = report.Report()

    @property
    def name(self) -> str:
        return "one"

    @property
    def control_kind(self) -> str:
        return "agent"

    async def execute(
        self,
        command: str,
        timeout: float | None = None,
        label: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        self.commands.append(command)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    async def ask[T](self, what: str, call: object, timeout: float) -> T:
        found = self.listed.pop(0) if len(self.listed) > 1 else self.listed[0]
        return found  # type: ignore[return-value]  # only `devices` is asked here


class Console(Scripted):
    @property
    def control_kind(self) -> str:
        return "routeros"


def run[T](main: Callable[[], Awaitable[T]]) -> T:
    return anyio.run(main)


def device(name: str, *addresses: AddressInfo) -> DeviceInfo:
    return {"name": name, "mac": "", "mtu": 1500, "up": True, "carrier": True, "addresses": addresses}


def address(text: str, *, tentative: bool = False) -> AddressInfo:
    return {"address": text, "prefix": 24, "family": 6 if ":" in text else 4, "tentative": tentative}


def test_each_kind_of_route_is_read() -> None:
    default, link, via6, blackhole, multipath = net.parse_routes(ROUTES)
    assert default["nexthops"] == ({"gateway": "10.1.0.254", "device": "lan0"},)
    assert (link["nexthops"], link["protocol"], link["source"]) == (
        ({"gateway": None, "device": "lan0"},),
        "kernel",
        "10.1.0.1",
    )
    assert via6["nexthops"] == ({"gateway": "fe80::1", "device": "lan0"},)
    assert (blackhole["kind"], blackhole["nexthops"]) == ("blackhole", ())
    assert [hop["gateway"] for hop in multipath["nexthops"]] == ["10.1.0.2", "10.2.0.2"]
    assert (multipath["protocol"], multipath["metric"], multipath["mtu"]) == ("bgp", 20, None)


def test_a_cached_path_mtu_is_the_routes() -> None:
    [route] = net.parse_routes(CACHED)
    assert route["mtu"] == 1400


def test_no_routes_is_an_empty_answer() -> None:
    assert net.parse_routes("") == net.parse_routes("[]") == ()


@pytest.mark.parametrize(
    ("target", "command"),
    [
        (None, "ip -json -4 route show"),
        ("default", "ip -json -4 route show default"),
        ("10.9.0.0/24", "ip -json -4 route show 10.9.0.0/24"),
        ("fd00:9::/64", "ip -json -6 route show fd00:9::/64"),
    ],
)
def test_a_target_picks_its_own_family(target: str | None, command: str) -> None:
    vm = Scripted(CommandResult(0, "[]", ""))
    run(lambda: vm.net.routes(target))
    assert vm.commands == [command]


def test_a_route_that_is_not_there_is_not_removed() -> None:
    vm = Scripted(CommandResult(0, "[]", ""))
    run(lambda: vm.net.remove_route("10.9.0.0/24"))
    assert vm.commands == ["ip -json -4 route show 10.9.0.0/24"]


def test_what_a_ping_printed_is_read() -> None:
    assert net.parse_ping(ANSWERED) == {
        "sent": 2,
        "received": 2,
        "shortest_ms": 0.019,
        "average_ms": 0.022,
        "longest_ms": 0.025,
        "ttl": 64,
    }
    busybox = net.parse_ping(BUSYBOX)
    assert (busybox["shortest_ms"], busybox["average_ms"], busybox["longest_ms"]) == (0.020, 0.031, 0.042)
    assert net.parse_ping(SILENT) == {**net.NOT_SENT, "sent": 1}


def test_an_option_shows_only_when_asked_for() -> None:
    assert net.ping_command("a", 2, 5) == "ping -c 2 -W 5 a"
    assert (
        net.ping_command("a", 1, 0.5, 0.2, 1400, "vec1", fragment=False)
        == "ping -c 1 -W 0.5 -i 0.2 -s 1400 -I vec1 -M do a"
    )


@pytest.mark.parametrize(
    "done",
    [
        CommandResult(1, SILENT, ""),
        CommandResult(2, "", "ping: connect: Network is unreachable"),
        CommandResult(2, "", "ping: connect: Invalid argument"),
        CommandResult(2, "", "ping: nosuch.invalid: Name or service not known"),
    ],
)
def test_a_peer_that_cannot_answer_does_not(done: CommandResult) -> None:
    assert run(lambda: Scripted(done).net.answers("10.1.0.77")) is False


@pytest.mark.parametrize(
    "done",
    [
        CommandResult(127, "", "sh: ping: not found"),
        CommandResult(2, "", "ping: SO_BINDTODEVICE nodev: No such device"),
        CommandResult(1, "", "ping: invalid -s value: '70000': out of range: 0 <= value <= 65507"),
        CommandResult(2, "", "ping: option requires an argument -- 'Q'\n\nUsage\n  ping [options] <destination>"),
    ],
)
def test_a_ping_that_never_ran_is_an_error_and_not_silence(done: CommandResult) -> None:
    with pytest.raises(MachineError, match=r"\[one\] ping"):
        run(lambda: Scripted(done).net.answers("10.1.0.77"))


@pytest.mark.parametrize(
    ("done", "sent"),
    [(CommandResult(1, SILENT, ""), 1), (CommandResult(2, "", "ping: connect: Network is unreachable"), 0)],
)
def test_unchecked_silence_is_an_answer(done: CommandResult, sent: int) -> None:
    answer = run(lambda: Scripted(done).net.ping("10.1.0.77", check=False))
    assert (answer["sent"], answer["received"]) == (sent, 0)


def test_a_ping_with_no_answer_raises() -> None:
    with pytest.raises(MachineError, match=r"\[one\] no answer from 10\.1\.0\.77"):
        run(lambda: Scripted(CommandResult(1, SILENT, "")).net.ping("10.1.0.77"))


@pytest.mark.parametrize("call", [lambda vm: vm.net.answers("a"), lambda vm: vm.net.routes()])
def test_a_console_guest_refuses_and_runs_nothing(call: Callable[[Machine], Awaitable[object]]) -> None:
    vm = Console(CommandResult(1, "", "bad command name ping"))
    with pytest.raises(MachineError, match="needs the guest's agent, and this guest runs routeros"):
        run(lambda: call(vm))
    assert vm.commands == []


def test_a_tentative_address_is_waited_for() -> None:
    held = (device("vec0", address("fd00::5", tentative=True)),)
    ready = (device("vec0", address("fd00::5")),)
    vm = Scripted(devices=[held, ready])
    run(lambda: vm.net.wait_address("fd00:0::5", "vec0", timeout=5))


def test_an_address_on_another_device_does_not_count() -> None:
    vm = Scripted(devices=[(device("vec0", address("10.0.0.1")), device("vec1"))])
    with pytest.raises(MachineError, match=r"address 10\.0\.0\.1: not reached.*:\nvec0: 10\.0\.0\.1\nvec1: no address"):
        run(lambda: vm.net.wait_address("10.0.0.1", "vec1", timeout=0.1))


def test_a_device_that_is_not_there_names_the_others() -> None:
    vm = Scripted(devices=[(device("lo"), device("vec0"))])
    with pytest.raises(MachineError, match=r"no device 'eth0'; it has: lo, vec0"):
        run(lambda: vm.net.device("eth0"))
