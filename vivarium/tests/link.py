"""checks.link: `vivarium.uplink.link` and `vivarium.lan.link` shape both directions.

`a`'s uplink sends with 10 ms and receives with 30 ms, so `a` to `b`
takes 40 ms; `c`'s `vec1` has 30 ms, so `a` to `c` on `slow` takes 60 ms.
`c`'s uplink receives at 20 Mbit/s and sends at 5. The minimum round trip,
not the mean: the first ping waits for ARP, which crosses the link too.
Under load, a ping to `c` waits at most for `c`'s buffer of 100 ms, not
for every frame TCP has sent.
`d` runs its own relay and shapes its own `vec0` with 25 ms: a TCP
handshake with its relay takes 50 ms.
Negative control: `b` and `c` have no delay on the uplink, and `b` reaches
`c` in under a millisecond or two.
"""

from __future__ import annotations

import json

import anyio
from vivarium_runner import Machine, Machines


async def rtt(source: Machine, target: str) -> float:
    """The shortest round trip from *source* to *target*, in milliseconds."""
    out = (await source.succeed(f"ping -c 10 -i 0.2 -q {target}")).stdout
    summary = out.splitlines()[-1]
    # rtt min/avg/max/mdev = 40.4/40.5/40.6/0.03 ms
    return float(summary.split("=")[1].split("/")[0])


async def within(source: Machine, target: str, low: float, high: float) -> None:
    took = await rtt(source, target)
    if not low <= took <= high:
        raise AssertionError(f"{source.name} to {target}: {took} ms, not {low} to {high} ms")
    source.say(f"to {target}: {took} ms")


async def connect_ms(source: Machine, url: str) -> float:
    """The shortest TCP handshake from *source* to *url*, in milliseconds.

    Not a ping: a guest's own relay answers ICMP with the host's reply,
    which a Nix build has none of. The relay's namespace takes the
    handshake itself, so it measures the guest's own cable.
    """
    times: list[float] = []
    for _ in range(5):
        done = await source.execute(
            f"curl --silent --output /dev/null --max-time 5 --write-out '%{{time_connect}}' {url}"
        )
        times.append(float(done.stdout) * 1000)
    return min(times)


async def speed(client: Machine, server: Machine, direction: str, mbit: float) -> None:
    """iperf3 from *client* to *server*, or back with `--reverse`: about *mbit*."""
    await server.succeed("iperf3 --server --daemon --one-off")
    out = (await client.succeed(f"iperf3 --client {server.name}.lab.test --time 5 --json {direction}")).stdout
    took = json.loads(out)["end"]["sum_received"]["bits_per_second"] / 1e6
    if not 0.6 * mbit <= took <= 1.05 * mbit:
        raise AssertionError(f"{client.name} {direction or 'to'} {server.name}: {took:.1f} Mbit/s, not {mbit}")
    client.say(f"{direction or 'to'} {server.name}: {took:.1f} Mbit/s")


async def test(vms: Machines) -> None:
    a, b, c, d = vms["a"], vms["b"], vms["c"], vms["d"]
    # The shaping units run before multi-user.target.
    for vm in (vms["router"], a, c, d):
        await vm.wait_for_unit("multi-user.target")

    took = await connect_ms(d, "http://10.0.2.2:9/")
    if not 50 <= took <= 55:
        raise AssertionError(f"d to its relay: {took} ms, not 50 to 55 ms")
    d.say(f"to its relay: {took} ms")

    await within(b, "c.lab.test", 0, 5)
    await within(a, "b.lab.test", 40, 45)
    await within(a, "10.120.0.2", 60, 65)

    loaded: list[float] = []

    async def ping_under_load() -> None:
        await anyio.sleep(2)
        out = (await a.succeed("ping -c 6 -i 0.5 -q c.lab.test")).stdout
        loaded.append(float(out.splitlines()[-1].split("=")[1].split("/")[2]))

    async with anyio.create_task_group() as group:
        group.start_soon(speed, b, c, "", 20)
        group.start_soon(ping_under_load)
    # a's 40 ms, the 100 ms buffer, and a 65000-byte frame at 20 Mbit/s: 26 ms.
    # Measured: 166 (container) to 222 ms (QEMU); with no bound, 1.2 s.
    if loaded[0] > 300:
        raise AssertionError(f"a to c under load: at most {loaded[0]} ms, not under 300 ms")
    a.say(f"to c.lab.test under load: at most {loaded[0]} ms")
    await speed(b, c, "--reverse", 5)
