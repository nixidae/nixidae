"""`vm.net` against a real kernel, resolver and peer."""

from __future__ import annotations

from http import HTTPStatus

from vivarium_runner import MachineError, Machines

PORT = 7777
BANNER = 7778
WEB = 8080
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
    if (answer["sent"], answer["received"], answer["ttl"]) != (3, 3, 64) or answer["average_ms"] is None:
        raise AssertionError(f"ping says {answer}")
    silence = await one.net.ping("10.77.0.9", 1, timeout=1, check=False)
    if silence["received"] != 0:
        raise AssertionError(f"an address nobody has answers: {silence}")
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
    await one.units.run("banner", ["socat", f"TCP-LISTEN:{BANNER},fork,reuseaddr", "EXEC:echo hello"])
    await one.net.wait_listening(BANNER, timeout=30)
    if (said := await two.net.exchange(one.ip, BANNER, device=two.interface("lab").name)) != b"hello\n":
        raise AssertionError(f"the banner is {said!r}")
    await one.units.run("echo", ["socat", f"UDP-RECVFROM:{PORT},fork", "PIPE"])

    async def echoed() -> bytes | None:
        try:
            return await two.net.exchange(one.ip or "", PORT, b"ping", udp=True, timeout=2)
        except MachineError:
            return None

    if (said := await two.until("the UDP echo", echoed, 30)) != b"ping":
        raise AssertionError(f"the echo is {said!r}")
    try:
        await two.net.exchange(one.ip, 9)
    except MachineError as error:
        if "refused" not in str(error):
            raise
    else:
        raise AssertionError("a port nobody listens on answered")
    print("[test] TCP and UDP peers answered, and a closed port is an error")

    bus = "/run/dbus/system_bus_socket"
    [listener] = [found for found in await one.net.unix_sockets(bus) if found["listening"]]
    if 1 not in listener["pids"]:
        raise AssertionError(f"systemd does not hold {bus}: {listener}")
    if (clients := await one.net.connections(BANNER)) != 0:
        raise AssertionError(f"{clients} connections to the banner are open")
    print(f"[test] {bus} is held by {listener['pids']}")

    await one.files.write_text("/srv/www/page", "a page")
    await one.units.start("web")
    page = await two.net.wait_http(f"http://{one.ip}:{WEB}/page", timeout=30)
    if page["body"] != b"a page" or page["headers"]["content-length"] != "6":
        raise AssertionError(f"the page is {page}")
    if (gone := await two.net.http(f"http://{one.ip}:{WEB}/none"))["status"] != HTTPStatus.NOT_FOUND:
        raise AssertionError(f"a page that is not there: {gone}")
    try:
        await two.net.wait_http(f"http://{one.ip}:{WEB}/none", timeout=2)
    except MachineError as error:
        if "status 404" not in str(error):
            raise
        print(f"[test] {error}")
    else:
        raise AssertionError("a wait for 200 took a 404")
    print("[test] a page was fetched, and a wait says what the server answers instead")

    if "127.0.0.1" not in await one.net.lookup("localhost"):
        raise AssertionError("localhost has no 127.0.0.1")
    if found := await one.net.lookup("nosuch.invalid"):
        raise AssertionError(f"nosuch.invalid is {found}")
    print("[test] the port listens, and the resolver answers")
