"""The server evaluates the client's nixpkgs work tree (nixidae/nixidae#738).

A real tree in place of the test's project: nixpkgs, committed in a git
work tree on the client's disk. The server evaluates `hello` and a
NixOS system from it through callbacks, and reads each file once: a
second pass on the same state reads none. The client records what each
evaluation read, and a run on a new server process with that record
sends those files at the mount and reads none back
(nixidae/nixidae#1710). A server that keeps the file contents on its
disk is sent nothing at all the next time: no file, and no chunk of
the tree's shape. After an edit to one file it is sent the one chunk
of the shape that changed (nixidae/nixidae#1707). The client keeps each
tree's shape by its fingerprint, so only the first run and the edit
describe the tree by reading it (nixidae/nixidae#1708). The rows say
what a mount and each pass cost at
the link the test declares, and how many files and bytes were sent and
read.
"""

from __future__ import annotations

import json
from typing import Any

from vivarium_runner import Machine, Machines

ROOT = "/root/nixpkgs"
# The client's record of what each evaluation read (nixidae/nixidae#1710).
READS = "/root/reads"
# Where the server keeps the file contents its states read, on the server.
CONTENTS = "/var/tmp/huggorm-contents"
# The client's shapes of the trees it described (nixidae/nixidae#1708).
SHAPES = "/root/shapes"
KEY = "/root/.ssh/id_ed25519"
EDITED = "README.md"
# A module every NixOS evaluation reads: a developer's edit.
MODULE = "nixos/modules/services/networking/ssh/sshd.nix"
GIT = "git -c user.name=client -c user.email=client@invalid"
EXPRS = {
    "hello": '(import ./. { system = "x86_64-linux"; }).hello.drvPath',
    "nixos": (
        '(import ./nixos/lib/eval-config.nix { system = "x86_64-linux"; modules = [ {'
        ' boot.loader.grub.enable = false; fileSystems."/" = { device = "/dev/sda"; fsType = "ext4"; };'
        ' system.stateVersion = "26.05"; } ]; }).config.system.build.toplevel.drvPath'
    ),
}


async def evaluated(
    client: Machine, settings: dict[str, Any], expr: str, *, stored: bool, edit: bool, module: bool = False
) -> dict[str, Any]:
    # Any: vivarium's settings, and the client's JSON report read by key.
    contents = f" --contents {CONTENTS}" if stored else ""
    # A file no evaluation reads: the edit changes the tree's shape alone.
    edited = f" --edit {EDITED}" if edit else ""
    if module:
        edited = f" --edit {MODULE} --edit-comment"
    result = await client.succeed(
        f"{settings['python']} {settings['client']}"
        f" --server {settings['server']} --key {KEY} --python {settings['python']}"
        f" --root {ROOT} --git --trace --repeat 2 --reads {READS} --shapes {SHAPES}{contents}{edited}"
        f" --expr '{expr}'",
        timeout=3600,
    )
    report: dict[str, Any] = json.loads(result.stdout)
    return report


async def test(vms: Machines) -> None:
    client = vms.client
    settings: dict[str, Any] = vms.settings  # Any: vivarium's settings, read by key.
    await client.succeed(
        f"cp -r --no-preserve=mode {settings['nixpkgs']} {ROOT}"
        f" && cd {ROOT} && git init --quiet && git add . && {GIT} commit --quiet --message nixpkgs",
        timeout=900,
    )
    files = int((await client.succeed(f"git -C {ROOT} ls-files | wc -l")).stdout)

    rows = []
    for name, expr in EXPRS.items():
        # Each run starts its own server process. The second shows the
        # tree with the record the first left. The last two keep file
        # contents on the server's disk: the first of them fills it, and
        # the second is sent nothing.
        whole = 0
        for run in ("first", "recorded", "stored", "stored again"):
            again = run == "stored again"
            report = await evaluated(client, settings, expr, stored=run.startswith("stored"), edit=again)
            if not str(report["value"]).endswith(".drv"):
                raise AssertionError(f"{name}: not a derivation: {report['value']}")
            cold, warm = report["passes"]
            if warm["calls"]:
                raise AssertionError(f"{name}: a second pass on the same state read the client: {warm['calls']}")
            # The trace holds a line per file, a batch's files included
            # (nixidae/nixidae#1735); the calls count a batch once.
            trace = report["trace"]
            reads = [size for hook, _, size in trace if hook in {"read_file", "read_files"}]
            singles = sum(1 for hook, _, _ in trace if hook == "read_file")
            calls = cold["calls"]
            batches = calls.get("read_files", 0)
            if (
                len(reads) != len(trace)
                or singles != calls.get("read_file", 0)
                or sum(calls.values()) != singles + batches
                or (len(reads) > singles) != bool(batches)
            ):
                raise AssertionError(f"{name}: the trace holds other than the first pass's reads: {dict(calls)}")
            sent = report["sent"]
            if run != "first" and reads:
                raise AssertionError(f"{name} {run}: the server still read {len(reads)} files back")
            shape = report["shape_sent"]
            if run == "first":
                whole = shape
                if not shape:
                    raise AssertionError(f"{name}: a server process of its own was sent no shape")
            if again and sent["files"]:
                raise AssertionError(f"{name}: a server that keeps file contents was sent {sent['files']} files")
            if again and shape:
                raise AssertionError(f"{name}: a server that keeps the shape was sent {shape} B of it")
            # The tree has not changed since the first run described it.
            kept = report["kept"]
            if run != "first" and not kept["describe"]:
                raise AssertionError(f"{name} {run}: the client described an unchanged tree again")
            seconds = report["seconds"]
            row = (
                f"{settings['linkName']}  {name} {run}:  describe {seconds['describe']:.2f}s"
                f"{' kept' if kept['describe'] else ''}"
                f"  connect {seconds['connect']:.2f}s  mount {seconds['mount']:.2f}s"
                f" sending {sent['files']} files of {sent['size']} B and {shape} B of shape"
                f"  cold {cold['seconds']:.2f}s for {len(reads)} reads of {sum(reads)} B"
                f" ({len(reads) - singles} in {batches} batches)"
                f"  again {warm['seconds']:.2f}s  recorded {report['recorded']}"
            )
            if again:
                edited_shape = report["edited_shape_sent"]
                # One chunk of about 110: the edit sends that chunk alone.
                if not 0 < edited_shape < whole // 20:
                    raise AssertionError(f"{name}: an edit sent {edited_shape} B of a {whole} B shape")
                if report["edited"]["calls"]:
                    raise AssertionError(f"{name}: after an edit the server read {report['edited']['calls']}")
                if kept["describe_edited"]:
                    raise AssertionError(f"{name}: an edited tree was answered with a kept shape")
                row += (
                    f"  edited: describe {seconds['describe_edited']:.2f}s"
                    f"  mount {seconds['mount_edited']:.2f}s, {edited_shape} B of shape"
                )
            rows.append(row)

    # A developer's loop: edit a module the evaluation reads, on a server
    # that keeps every other file. The server reads the one edited file
    # and evaluates the system again.
    report = await evaluated(client, settings, EXPRS["nixos"], stored=True, edit=False, module=True)
    edited = report["edited"]
    if edited["calls"] != {"read_file": 1} or not str(report["edited_value"]).endswith(".drv"):
        raise AssertionError(f"nixos: after a module edit the server read {edited['calls']}")
    seconds = report["seconds"]
    rows.append(
        f"{settings['linkName']}  nixos module edit:  describe {seconds['describe_edited']:.2f}s"
        f"  mount {seconds['mount_edited']:.2f}s, {report['edited_shape_sent']} B of shape"
        f"  eval {edited['seconds']:.2f}s for {edited['calls']}"
    )
    print(f"[test] {files} files in the client's nixpkgs\n[test] link  expression  step\n" + "\n".join(rows))
