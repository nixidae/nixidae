"""The agent channel carries large requests from the host (nixidae/nixidae#1573).

A UML guest stopped answering for good after one write of 4000 bytes, and
after one command with an 11 KB heredoc. A write of 3500 bytes worked.
4096 bytes is the input buffer of the guest's tty, which the agent reads.
Past the tty's 640 KiB flip buffer limit a second fault lost a byte now
and then: 700 KB arrived, 800 KB did not. Large writes repeat, because one
pass does not clear a race.
"""

from __future__ import annotations

import hashlib
import os

from vivarium_runner import Machines

SIZES = (2000, 4000, 5636, 65_536)
LARGE = (800_000, 4 * 1024 * 1024)
REPEATS = 3
HEREDOC = 11_097


async def test(vms: Machines) -> None:
    one = vms.one
    for size in SIZES + tuple(s for s in LARGE for _ in range(REPEATS)):
        data = os.urandom(size)
        await one.files.write_bytes("/tmp/input", data)
        done = await one.succeed("sha256sum < /tmp/input", timeout=60)
        if done.stdout.split()[0] != hashlib.sha256(data).hexdigest():
            raise AssertionError(f"a write of {size} bytes reached the guest changed")
        print(f"[test] a write of {size} bytes, then a command: both answered")
    text = "x" * HEREDOC
    done = await one.succeed(f"cat <<'EOF' | wc -c\n{text}\nEOF", timeout=60)
    if int(done.stdout) != HEREDOC + 1:
        raise AssertionError(f"a heredoc of {HEREDOC} characters reached the guest as {done.stdout.strip()} bytes")
    print(f"[test] a command with a heredoc of {HEREDOC} characters answered")
    print(f"[test] {(await one.succeed('hostname')).stdout.strip()} still answers")
