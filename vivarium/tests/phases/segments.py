"""Several segments per guest, each interface named as declared.

`r` (UML) is on `a` as `left` and on `b` as `right`. `q` (QEMU) is on `a`
as `up`, `c` (a container) on `b` as `down`, and the two share `ll` with
link-local addresses only. Every name is checked against its MAC and its
addresses, and every link against the segment it claims: a ping out of
the wrong interface must fail, and nothing crosses from `a` to `b`.
"""

from __future__ import annotations

from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    for name, vm in vms.items():
        for nic in vm.spec.interfaces:
            device = await vm.net.device(nic.name)
            if device["mac"] != nic.mac:
                raise AssertionError(f"{name}: {nic.name} has MAC {device['mac']}, expected {nic.mac}")
            held = {f"{one['address']}/{one['prefix']}" for one in device["addresses"]}
            if missing := set(nic.addresses) - held:
                raise AssertionError(f"{name}: {nic.name} lacks {missing}: {held}")
        names = ", ".join(nic.name for nic in vm.spec.interfaces)
        print(f"[test] {name}: {names}, each with its MAC and addresses")

    r, q, c = vms.r, vms.q, vms.c
    await q.net.ping("r.a", 2, timeout=5)
    await q.net.ping("fd70:1::1", 2, timeout=5)
    await c.net.ping("r.b", 2, timeout=5)
    print("[test] q reaches r on a, over IPv4 and IPv6, and c reaches r on b")

    # The name maps to the segment it claims: out of the other one, no reply.
    await r.net.ping("10.70.1.2", 1, timeout=5, device=r.interface("a").name)
    assert not await r.net.answers("10.70.1.2", timeout=2, device=r.interface("b").name), "10.70.1.2 answers"
    assert not await q.net.answers("10.70.2.2", timeout=2), "10.70.2.2 answers"
    print("[test] r answers on a only through left, and nothing crosses from a to b")

    side = c.interface("ll").name
    [link_local] = [one["address"] for one in await c.net.addresses(side, family=6)]
    await q.net.ping(f"{link_local}%{q.interface('ll').name}", 2, timeout=5)
    assert not await q.net.answers(f"{link_local}%{q.interface('a').name}", timeout=2), (
        f"{link_local}%{q.interface('a').name} answers"
    )
    print(f"[test] q reaches c's {link_local} over ll, and not over a")
