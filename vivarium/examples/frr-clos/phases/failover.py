"""A leaf loses one spine, then both, then gets them back.

With one uplink the fabric carries on over the other spine. With none
the leaf is cut off. With both back it spreads over two spines again.

The runner cuts a link on the host (`vms.segment(...).cut()`), not
`ip link set down`: the link stays up and BGP finds out from its hold
timer, as in a real failure. Under UML a link once down never comes up
again: the vector driver closes the segment fd on down (measured:
"Network is unreachable" on up).
"""

from __future__ import annotations

from fabric import CONVERGE, established, loopbacks, spread
from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    clos = vms.settings["clos"]
    spines = list(clos["spines"])
    leaves = list(clos["leaves"])
    leaf, other = vms[leaves[0]], leaves[-1]
    addresses = loopbacks(vms)
    target, source = addresses[other], addresses[leaf.name]
    servers = clos["servers"]
    tenant = next(name for name, server in servers.items() if server["leaf"] == leaf.name)
    remote = next(server["address"] for server in servers.values() if server["leaf"] == other)
    uplinks = [vms.segment(f"{leaf.name}-{spine}") for spine in spines]

    await uplinks[0].cut()
    await spread(leaf, target, 1)
    await leaf.net.wait_answers(target, CONVERGE, device=source)
    await vms[tenant].net.wait_answers(remote, CONVERGE)
    print(f"[test] without {spines[0]}, {leaf.name} reaches {other} over {spines[1]}, and so does {tenant}")

    for uplink in uplinks[1:]:
        await uplink.cut()
    await leaf.net.wait_silent(target, CONVERGE, device=source)
    await vms[tenant].net.wait_silent(remote, CONVERGE)
    print(f"[test] with every uplink down, {leaf.name} and {tenant} reach nothing")

    for uplink in uplinks:
        await uplink.restore()
    await established(leaf)
    await spread(leaf, target, len(spines))
    await vms[tenant].net.wait_answers(remote, CONVERGE)
    print(f"[test] with the uplinks back, {leaf.name} spreads over {len(spines)} spines again")
