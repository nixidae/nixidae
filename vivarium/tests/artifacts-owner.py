#!/usr/bin/env python3
"""Whose are the files a guest user writes to /artifacts?

On the host: the caller's, whichever guest user wrote them, so the caller
reads and removes them while the run goes on (nixidae/nixidae#1064). In
the guest: the writer's, so a user still enters the 0700 directory it made.

The host half holds where the run's namespace maps guest ids apart from
root, which is a run by hand. In a `uid-range` build there is no caller to
own them, and the guest half alone is checked.
"""

from __future__ import annotations

import os
import shlex

from vivarium_runner import Machines
from vivarium_runner.backends.host import separate_ids

WRITES = """
set -eu
umask 077
mkdir -m 700 /artifacts/owner
install -m 600 /dev/null /artifacts/owner/log
echo first >> /artifacts/owner/log
chmod 640 /artifacts/owner/log
mkdir /artifacts/owner/deeper
echo deeper > /artifacts/owner/deeper/file
"""

AFTER_ROOT = """
set -eu
echo third >> /artifacts/owner/log
chmod 600 /artifacts/owner/log
cat /artifacts/owner/log
ls /artifacts/owner/deeper
"""


async def test(vms: Machines) -> None:
    vm = vms.one
    await vm.succeed(f"runuser -u tester -- sh -c {shlex.quote(WRITES)}")
    print("[test] tester made a 0700 directory and a 0600 file, and chmodded it")
    await vm.succeed("echo second >> /artifacts/owner/log")
    shown = await vm.succeed(f"runuser -u tester -- sh -c {shlex.quote(AFTER_ROOT)}")
    lines = shown.stdout.split()
    assert lines[:3] == ["first", "second", "third"], f"the log reads {lines!r}"
    print("[test] root appended, and tester appended and chmodded again after it")

    here = vms.artifacts / "one" / "owner"
    if not separate_ids():
        print("[test] this namespace maps one range of ids: no caller owns the files")
        return
    paths = [here, *here.rglob("*")]
    strangers = [
        f"{path} {status.st_uid}:{status.st_gid}"
        for path in paths
        if ((status := path.lstat()).st_uid, status.st_gid) != (os.getuid(), os.getgid())
    ]
    assert not strangers, (
        f"files on the host that the caller does not own (ids as the run's namespace maps them;"
        f" the caller is {os.getuid()}:{os.getgid()}):\n" + "\n".join(strangers)
    )
    print(f"[test] the caller owns all {len(paths)} paths on the host")
