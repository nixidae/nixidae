"""The server evaluates the client's nixpkgs work tree (nixidae/nixidae#738).

A real tree in place of the test's project: nixpkgs, committed in a git
work tree on the client's disk. The server evaluates `hello` and a
NixOS system from it through callbacks, and reads each file once: a
second pass on the same state reads none. The client records what each
evaluation read, and a run on a new server process with that record
sends those files at the mount and reads none back
(nixidae/nixidae#1710). The rows say what a mount and each pass cost at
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
KEY = "/root/.ssh/id_ed25519"
GIT = "git -c user.name=client -c user.email=client@invalid"
EXPRS = {
    "hello": '(import ./. { system = "x86_64-linux"; }).hello.drvPath',
    "nixos": (
        '(import ./nixos/lib/eval-config.nix { system = "x86_64-linux"; modules = [ {'
        ' boot.loader.grub.enable = false; fileSystems."/" = { device = "/dev/sda"; fsType = "ext4"; };'
        ' system.stateVersion = "26.05"; } ]; }).config.system.build.toplevel.drvPath'
    ),
}


async def evaluated(client: Machine, settings: dict[str, Any], expr: str) -> dict[str, Any]:
    # Any: vivarium's settings, and the client's JSON report read by key.
    result = await client.succeed(
        f"{settings['python']} {settings['client']}"
        f" --server {settings['server']} --key {KEY} --python {settings['python']}"
        f" --root {ROOT} --git --trace --repeat 2 --reads {READS} --expr '{expr}'",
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
        # Each run starts its own server process: cold. The second shows
        # the tree with the record the first left.
        for run in ("first", "recorded"):
            report = await evaluated(client, settings, expr)
            if not str(report["value"]).endswith(".drv"):
                raise AssertionError(f"{name}: not a derivation: {report['value']}")
            cold, warm = report["passes"]
            if warm["calls"]:
                raise AssertionError(f"{name}: a second pass on the same state read the client: {warm['calls']}")
            reads = [size for hook, _, size in report["trace"] if hook == "read_file"]
            if len(reads) != sum(cold["calls"].values()):
                raise AssertionError(f"{name}: the trace holds other than the first pass's reads")
            sent = report["sent"]
            if run == "recorded" and reads:
                raise AssertionError(f"{name}: with the record the server still read {len(reads)} files back")
            seconds = report["seconds"]
            rows.append(
                f"{settings['linkName']}  {name} {run}:  describe {seconds['describe']:.2f}s"
                f"  connect {seconds['connect']:.2f}s  mount {seconds['mount']:.2f}s"
                f" sending {sent['files']} files of {sent['size']} B"
                f"  cold {cold['seconds']:.2f}s for {len(reads)} reads of {sum(reads)} B"
                f"  again {warm['seconds']:.2f}s  recorded {report['recorded']}"
            )
    print(f"[test] {files} files in the client's nixpkgs\n[test] link  expression  step\n" + "\n".join(rows))
