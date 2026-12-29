#!/usr/bin/env python3
"""A guest reclaims DAX ranges whose pages other processes keep mapping.

The window holds less than half of what the guest reads, so the kernel has
to take ranges back. It unmaps a range, and waits when something still holds
one of its pages. During the wait other processes fault the page in again,
and a mapped page is not idle: the wait never ends, and every reader then
sleeps for a free range.
"""

from __future__ import annotations

import anyio
from vivarium_runner import Machines

HOLDERS = 4

#: Seconds for ten passes over 1.2 GiB. A stalled reclaim has no end, so the limit only
#: has to be longer than a loaded host needs.
READ_TIMEOUT = 180

READ = "for pass in $(seq 10); do cat /etc/dax/read/* > /dev/null || exit 1; done"

#: What `dax_folio_put` and its like print when a range goes away under a mapping.
WARNINGS = "journalctl --dmesg --grep 'WARNING:|BUG:|blocked for more than' --quiet --no-pager || true"


async def test(vms: Machines) -> None:
    vm = vms.node
    for number in range(HOLDERS):
        lend = "lend" if number == 0 else ""
        await vm.succeed(
            f"systemd-run --service-type=notify --unit=hold-{number} python3 /etc/dax/hold.py /etc/dax/hold {lend}"
        )

    started = anyio.current_time()
    await vm.succeed(READ, timeout=READ_TIMEOUT)
    print(f"[test] read 12 GiB through the window in {anyio.current_time() - started:.1f}s")

    for number in range(HOLDERS):
        state = (await vm.succeed(f"systemctl show --property=ActiveState,Result hold-{number}")).stdout
        assert "ActiveState=active" in state, f"a process that maps the store died: {state}"
    warnings = (await vm.succeed(WARNINGS)).stdout.strip()
    assert not warnings, warnings
