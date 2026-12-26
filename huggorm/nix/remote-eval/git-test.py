"""The client shows the server a git work tree (nixidae/nixidae#1668).

The client fetches its own repository as Nix does, a commit plus the
uncommitted edits, and describes it: the NAR hash, the listing and each
file's hash. The server mounts it with no read back, and evaluating
reads only the files evaluated. After one edit the client shows the
tree again, and the server reads only that file. A second run sends
the files the server lacks after each mount, and the server reads
none back: all of them first, then the edited one. Then the edit is
committed and the server fetches that commit from the client's git
daemon itself, with no callbacks. The rows say what each step costs at
the link the test declares.
"""

from __future__ import annotations

import json
from typing import Any

from vivarium_runner import Machine, Machines

ROOT = "/root/repo"
CLIENT = "192.168.98.3"
KEY = "/root/.ssh/id_ed25519"
# Files the evaluation never reads, as most of a real repository: the
# callbacks never cross them, and `Form.CONTENTS` sends every one. A
# chosen size, not a measured one; random bytes, so no file repeats.
UNREAD_FILES = 200
UNREAD_BYTES = 16384
EXPR = "(import ./default.nix) // { untracked = builtins.pathExists ./untracked.txt; }"
GIT = "git -c user.name=client -c user.email=client@invalid"


async def shown(client: Machine, settings: dict[str, Any], *, send: bool) -> dict[str, Any]:
    """With `send`, the client sends the files the server lacks after
    each mount, and the server reads none back."""
    # Any: vivarium's settings, and the client's JSON report read by key.
    result = await client.succeed(
        f"{settings['python']} {settings['client']}"
        f" --server {settings['server']} --key {KEY} --python {settings['python']}"
        f" --root {ROOT} --git --edit live.txt --repeat 2 --expr '{EXPR}'" + (" --send" if send else ""),
        timeout=600,
    )
    report: dict[str, Any] = json.loads(result.stdout)
    return report


def check(report: dict[str, Any], *, send: bool) -> None:
    # Any: the client's JSON report.
    value = report["value"]
    if value["live"] not in {"dirty\n", "sent\n"} or value["imported"] != 42 or value["untracked"]:
        raise AssertionError(f"the work tree is not the commit plus its edit: {value}")
    # With `send`, the client reads each file it sends through the same
    # accessor; a read the server asked for would be one more.
    expected = {"read_file": report["sent"]["files"]} if send else {}
    if report["calls_mount"] != expected:
        raise AssertionError(f"a mount with the tree's shape read the client: {report['calls_mount']}")
    cold, warm = report["passes"]
    # The project's copy of `src` reads its files in one batch (nixidae/nixidae#1735).
    if set(cold["calls"]) != (set() if send else {"read_file", "read_files"}):
        raise AssertionError(f"a cold pass read the client for more than it lacked: {cold['calls']}")
    if warm["calls"]:
        raise AssertionError(f"a warm pass read the client: {warm['calls']}")
    edited = report["edited"]
    if edited["calls"] != ({} if send else {"read_file": 1}) or not report["edited_value"]["live"].startswith(
        "edited "
    ):
        raise AssertionError(f"after one edit the server read more than the edited file: {edited}")
    if send and (report["sent"]["files"] != report["sent"]["kept"] or report["edited_sent"]["files"] != 1):
        raise AssertionError(f"the client sent other than what the server lacked: {report}")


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
    client = vms.client
    settings: dict[str, Any] = vms.settings  # Any: vivarium's settings, read by key.
    await client.succeed("git daemon --reuseaddr --export-all --base-path=/root --detach")

    link = settings["linkName"]
    await client.files.remove(ROOT, recursive=True)
    await client.files.copy(settings["project"], ROOT)
    await client.succeed(
        f"mkdir {ROOT}/unread && for i in $(seq {UNREAD_FILES}); do"
        f" head -c {UNREAD_BYTES} /dev/urandom > {ROOT}/unread/$i; done"
    )
    await client.files.write_text(f"{ROOT}/live.txt", "committed\n")
    await client.succeed(f"cd {ROOT} && git init --quiet && git add . && {GIT} commit --quiet --message committed")
    await client.files.write_text(f"{ROOT}/live.txt", "dirty\n")
    await client.files.write_text(f"{ROOT}/untracked.txt", "1\n")
    rows = []
    for send in (False, True):
        if send:
            # Another tree than the run before, which the server's new
            # state has not read.
            await client.files.write_text(f"{ROOT}/live.txt", "sent\n")
        report = await shown(client, settings, send=send)
        check(report, send=send)
        seconds = report["seconds"]
        cold = report["passes"][0]
        edited = report["edited"]
        sent = (
            f"  sent {report['sent']['files']} files {report['sent']['size']} B,"
            f" again {report['edited_sent']['files']} files {report['edited_sent']['size']} B"
            if send
            else ""
        )
        rows.append(
            f"{link}  {'contents' if send else 'callbacks'}:"
            f"  describe {seconds['describe']:.3f}s  connect {seconds['connect']:.2f}s"
            f"  mount {seconds['mount']:.3f}s  cold {cold['seconds']:.3f}s/{sum(cold['calls'].values())}"
            f"  describe again {seconds['describe_edited']:.3f}s  mount again {seconds['mount_edited']:.3f}s"
            f"  edited {edited['seconds']:.3f}s/{sum(edited['calls'].values())}{sent}"
        )
    # The edit `shown` made, committed: the tree the server fetches.
    rev = (await client.succeed(f"cd {ROOT} && {GIT} commit --quiet -am fetched && git rev-parse HEAD")).stdout
    far = await fetched(client, settings, rev.strip())
    cold = far["passes"][0]
    rows.append(
        f"{link}  fetched by the server: connect {far['seconds']['connect']:.2f}s"
        f"  mount {far['seconds']['mount']:.3f}s  cold {cold['seconds']:.3f}s/0"
    )
    print(
        f"[test] {UNREAD_FILES} unread files of {UNREAD_BYTES} B in the tree\n"
        "[test] link  step seconds/callbacks\n" + "\n".join(rows)
    )
