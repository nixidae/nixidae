"""`vm.net` against a real kernel, resolver and peer."""

from __future__ import annotations

from vivarium_runner import MachineError, Machines

PORT = 7777
ROUTED = "10.99.0.0/24"
EXTRA = "fd77::1"


async def test(vms: Machines) -> None:
    one, two = vms.one, vms.two
    if one.ip is None or two.ip is None:
        raise AssertionError("the guests have no address on the segment")
    lan = one.interface("lab")

    await one.net.wait_address(one.ip, lan.name)
    device = await one.net.device(lan.name)
    if (device["mac"], device["up"], device["carrier"]) != (lan.mac, True, True):
        raise AssertionError(f"{lan.name} is {device}, and Nix gave it {lan.mac}")
    [address] = await one.net.addresses(lan.name, family=4)
    if (address["address"], address["prefix"]) != (one.ip, 24):
        raise AssertionError(f"{lan.name} has {address}")
    # A new IPv6 address starts tentative, so this wait goes through duplicate address detection.
    await one.succeed(f"ip address add {EXTRA}/64 dev {lan.name}")
    await one.net.wait_address(EXTRA, lan.name, timeout=30)
    print(f"[test] {lan.name} has its MAC, its address and a new IPv6 address")

    [default] = await one.net.routes("default")
    if [hop["device"] for hop in default["nexthops"]] != ["vec0"]:
        raise AssertionError(f"the default route is {default}")
    if (route := await one.net.route_to(two.ip))["nexthops"] != ({"gateway": None, "device": lan.name},):
        raise AssertionError(f"the route to {two.ip} is {route}")
    await one.net.set_route(ROUTED, two.ip, lan.name)
    [route] = await one.net.routes(ROUTED)
    if route["nexthops"] != ({"gateway": two.ip, "device": lan.name},):
        raise AssertionError(f"the route to {ROUTED} is {route}")
    await one.net.remove_route(ROUTED)
    await one.net.remove_route(ROUTED)
    if left := await one.net.routes(ROUTED):
        raise AssertionError(f"{ROUTED} still has {left}")
    print("[test] a route came and went")

    answer = await one.net.ping(two.ip, 3, interval=0.2)
    if (answer["sent"], answer["received"]) != (3, 3) or answer["average_ms"] is None:
        raise AssertionError(f"ping says {answer}")
    if not await one.net.answers(two.ip, device=lan.name, size=1000, fragment=False):
        raise AssertionError(f"{two.ip} does not answer 1000 bytes")
    if await one.net.answers("10.77.0.9", timeout=1):
        raise AssertionError("an address nobody has answers")
    for device_name, size in (("nodev", None), (None, 70000)):
        try:
            await one.net.answers(two.ip, device=device_name, size=size)
        except MachineError:
            continue
        raise AssertionError(f"a ping of {size} bytes through {device_name} was taken for silence")
    await two.succeed(f"ip link set {two.interface('lab').name} down")
    await one.net.wait_silent(two.ip, timeout=30)
    await two.succeed(f"ip link set {two.interface('lab').name} up")
    await one.net.wait_answers(two.ip, timeout=60)
    print("[test] the peer answered, went silent and came back; a wrong option is an error")

    await one.units.run("listener", ["socat", f"TCP-LISTEN:{PORT},fork,reuseaddr", "PIPE"])
    await one.net.wait_listening(PORT, timeout=30)
    if "127.0.0.1" not in await one.net.lookup("localhost"):
        raise AssertionError("localhost has no 127.0.0.1")
    if found := await one.net.lookup("nosuch.invalid"):
        raise AssertionError(f"nosuch.invalid is {found}")
    print("[test] the port listens, and the resolver answers")
