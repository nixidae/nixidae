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

Phase `runtime`: a phase changes a cable and puts it back.

The phase holds `a` to `d` and not the router, so `Machine.link` reaches
the router's port to a routed guest without it.

Equivalence: after `reset`, each shaped device has the qdiscs it booted
with, so `vivarium-link apply` at boot and at run time are one thing.
Behaviour: `b`'s plain uplink takes 50 ms, and `b` to `c` goes from under
5 ms to 100; `reset` brings it back. `c`'s own `vec1` and `d`'s own
`vec0` change the same way. Negative control: `b` to `c` before the set.
"""

from __future__ import annotations

import json

import anyio
from vivarium_runner import Direction, Link, LinkControl, LinkError, Machine, MachineError, Machines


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
    if vms.phase == "runtime":
        await runtime(vms)
        return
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


async def qdiscs(control: LinkControl) -> list[dict[str, object]]:
    """What tc shows on the shaping device and on the IFB devices, less
    netem's random seed, which each apply draws anew."""
    device = control.route.device
    shown = await control.shaper.succeed(
        f"tc -j qdisc show dev {device}; tc -j filter show dev {device} ingress; "
        f"for ifb in /sys/class/net/ifb-*; do tc -j qdisc show dev ${{ifb##*/}}; done"
    )
    entries: list[dict[str, object]] = [entry for line in shown.stdout.splitlines() for entry in json.loads(line)]
    for entry in entries:
        options = entry.get("options")
        if isinstance(options, dict):
            options.pop("seed", None)
    return entries


async def runtime(vms: Machines) -> None:
    """Phase `runtime`: change cables and put them back."""
    a, b, d = vms["a"], vms["b"], vms["d"]

    for control in (vms.link("a"), vms.link("c"), vms.link("c", "vec1"), vms.link("d")):
        booted = await qdiscs(control)
        await control.reset()
        again = await qdiscs(control)
        if again != booted:
            raise AssertionError(f"{control.guest.name} {control.device}: reset gives\n{again}\nbooted with\n{booted}")
    b.say("reset gives each device the qdiscs it booted with")

    await within(b, "c.lab.test", 0, 5)
    lost: list[str] = []

    async def ping_through_the_change() -> None:
        out = (await b.execute("ping -c 100 -i 0.01 -q c.lab.test")).stdout
        lost.append(next(line for line in out.splitlines() if "packet loss" in line))

    async with anyio.create_task_group() as group:
        group.start_soon(ping_through_the_change)
        await anyio.sleep(0.3)
        await vms.link("b").set(Link(delay="50ms"))
    b.say(f"pings across the set: {lost[0]}")
    await within(b, "c.lab.test", 100, 105)
    await vms.link("b").set(Link(send=Direction(delay="20ms")))
    await within(b, "c.lab.test", 20, 25)
    await vms.link("b").reset()
    await within(b, "c.lab.test", 0, 5)

    await vms.link("c", "vec1").set(Link(delay="5ms"))
    await within(a, "10.120.0.2", 10, 15)
    await vms.link("c", "vec1").reset()
    await within(a, "10.120.0.2", 60, 65)

    await vms.link("d").set(Link(delay="10ms"))
    took = await connect_ms(d, "http://10.0.2.2:9/")
    if not 20 <= took <= 25:
        raise AssertionError(f"d to its relay at 10 ms: {took} ms, not 20 to 25 ms")
    await vms.link("d").reset()
    took = await connect_ms(d, "http://10.0.2.2:9/")
    if not 50 <= took <= 55:
        raise AssertionError(f"d to its relay after reset: {took} ms, not 50 to 55 ms")
    d.say("its own vec0: 10 ms, then 25 ms again")

    try:
        await vms.link("b", "vec9").reset()
    except MachineError as error:
        if "no device 'vec9'" not in str(error):
            raise
    else:
        raise AssertionError("b has no vec9, and vivarium-link took it")
    try:
        Link(delay="fast")
    except LinkError:
        pass
    else:
        raise AssertionError("Link took a delay tc cannot read")
    await within(a, "b.lab.test", 40, 45)
