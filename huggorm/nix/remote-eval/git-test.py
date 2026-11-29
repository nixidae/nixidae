"""The client shows the server a git work tree (nixidae/nixidae#1668).

The client fetches its own repository as Nix does, a commit plus the
uncommitted edits, and describes it: the NAR hash, the listing and each
file's hash. The server mounts it with no read back, and evaluating
reads only the files evaluated. After one edit the client shows the
tree again, and the server reads only that file. Then the edit is
committed and the server fetches that commit from the client's git
daemon itself, with no callbacks. At each round-trip time the rows say
what each step costs.
"""

from __future__ import annotations

import json
from typing import Any

from vivarium_runner import Machine, Machines

ROOT = "/root/repo"
CLIENT = "192.168.98.3"
KEY = "/root/.ssh/id_ed25519"
# One-way delay on each guest's link: a round trip is twice this.
DELAYS_MS = (0, 25, 75)
EXPR = "(import ./default.nix) // { untracked = builtins.pathExists ./untracked.txt; }"
GIT = "git -c user.name=client -c user.email=client@invalid"


async def shown(client: Machine, settings: dict[str, Any]) -> dict[str, Any]:
    # Any: vivarium's settings, and the client's JSON report read by key.
    result = await client.succeed(
        f"{settings['python']} {settings['client']}"
        f" --server {settings['server']} --key {KEY} --python {settings['python']}"
        f" --root {ROOT} --git --edit live.txt --repeat 2 --expr '{EXPR}'",
        timeout=600,
    )
    report: dict[str, Any] = json.loads(result.stdout)
    return report


def check(report: dict[str, Any]) -> None:
    # Any: the client's JSON report.
    value = report["value"]
    if value["live"] != "dirty\n" or value["imported"] != 42 or value["untracked"]:
        raise AssertionError(f"the work tree is not the commit plus its edit: {value}")
    if report["calls_mount"]:
        raise AssertionError(f"a mount with the tree's shape read the client: {report['calls_mount']}")
    cold, warm = report["passes"]
    if set(cold["calls"]) != {"read_file"}:
        raise AssertionError(f"the server asked for more than file contents: {cold['calls']}")
    if warm["calls"]:
        raise AssertionError(f"a warm pass read the client: {warm['calls']}")
    edited = report["edited"]
    if edited["calls"] != {"read_file": 1} or not report["edited_value"]["live"].startswith("edited "):
        raise AssertionError(f"after one edit the server read more than the edited file: {edited}")


async def fetched(client: Machine, settings: dict[str, Any], rev: str) -> dict[str, Any]:
    """The server fetches the commit from the client's git daemon itself:
    `show` picks that form for a URL that is not on the client's disk."""
    # Any: vivarium's settings, and the client's JSON report read by key.
    result = await client.succeed(
        f"{settings['python']} {settings['client']}"
        f" --server {settings['server']} --key {KEY} --python {settings['python']}"
        f" --root {ROOT} --fetch-from git://{CLIENT}/repo --rev {rev} --load-config"
        f" --repeat 2 --expr '{EXPR}'",
        timeout=600,
    )
    report: dict[str, Any] = json.loads(result.stdout)
    value = report["value"]
    if report["form"] != "fetch" or value["imported"] != 42 or value["untracked"]:
        raise AssertionError(f"the server did not fetch the commit: {report['form']} {value}")
    if not value["live"].startswith("edited ") or any(p["calls"] for p in report["passes"]):
        raise AssertionError(f"a fetched tree read the client: {report}")
    return report


async def test(vms: Machines) -> None:
    server, client = vms.server, vms.client
    settings: dict[str, Any] = vms.settings  # Any: vivarium's settings, read by key.
    await client.succeed("git daemon --reuseaddr --export-all --base-path=/root --detach")

    rows = []
    for delay in DELAYS_MS:
        await client.succeed(f"rm -rf {ROOT} && cp -r --no-preserve=mode {settings['project']} {ROOT}")
        await client.succeed(
            f"cd {ROOT} && echo committed > live.txt && git init --quiet"
            f" && git add . && {GIT} commit --quiet --message {delay}"
            " && echo dirty > live.txt && echo 1 > untracked.txt"
        )
        for vm in (server, client):
            await vm.succeed(f"tc qdisc replace dev vec1 root netem delay {delay}ms")
        report = await shown(client, settings)
        check(report)
        seconds = report["seconds"]
        cold = report["passes"][0]
        edited = report["edited"]
        rows.append(
            f"{2 * delay:>4} ms  describe {seconds['describe']:.3f}s  connect {seconds['connect']:.2f}s"
            f"  mount {seconds['mount']:.3f}s/0  cold {cold['seconds']:.3f}s/{sum(cold['calls'].values())}"
            f"  describe again {seconds['describe_edited']:.3f}s"
            f"  edited {edited['seconds']:.3f}s/{sum(edited['calls'].values())}"
        )
        # The edit `shown` made, committed: the tree the server fetches.
        rev = (await client.succeed(f"cd {ROOT} && {GIT} commit --quiet -am fetched && git rev-parse HEAD")).stdout
        # A cold fetch: the server's git cache would hold the objects of
        # the commits before.
        await server.succeed("rm -rf /root/.cache/nix")
        far = await fetched(client, settings, rev.strip())
        cold = far["passes"][0]
        rows.append(
            f"{2 * delay:>4} ms  fetched by the server: connect {far['seconds']['connect']:.2f}s"
            f"  mount {far['seconds']['mount']:.3f}s  cold {cold['seconds']:.3f}s/0"
        )
    for vm in (server, client):
        await vm.succeed("tc qdisc del dev vec1 root")
    print("[test] rtt  step seconds/callbacks\n" + "\n".join(rows))
