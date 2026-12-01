"""`vivarium give` against this run: a store path the host has and the
guest was not booted with becomes valid in the guest, with no switch.

Run by hand, not in the sandbox: `give` reads the host's store through
its daemon, which a build has none of. See `internal.give`.
"""

from __future__ import annotations

import json

import anyio
from vivarium_runner import MachineError, Machines


async def test(vms: Machines) -> None:
    cli, path = vms.settings["vivarium"], vms.settings["path"]
    out = vms.access.parent
    one = vms.one

    async def give(*paths: str) -> dict[str, list[str]]:
        done = await anyio.run_process([cli, "give", "--out", str(out), "--node", "one", *paths], check=False)
        if done.returncode != 0:
            raise MachineError(f"give {paths} exited {done.returncode}: {done.stderr.decode(errors='replace')}")
        found = json.loads(done.stdout)
        if not isinstance(found, dict):
            raise MachineError(f"give printed {found!r}, not an object")
        return found

    if (await one.execute(f"test -e {path}")).returncode == 0:
        raise MachineError(f"{path} is in the guest before `give`: this proves nothing")
    one.say("missing before give")

    added = await give(path)
    if path not in added.get("one", []):
        raise MachineError(f"give did not report {path} new to one: {added}")
    one.say(f"give added {len(added['one'])} paths")

    await one.succeed(f"{path}/bin/hello")
    await one.succeed(f"nix-store --check-validity {path}")
    one.say("it runs, and the guest's database holds it")

    if (again := await give(path)) != {"one": []}:
        raise MachineError(f"a second give added {again}")
    one.say("a second give adds nothing")

    absent = "/nix/store/" + "0" * 32 + "-absent"
    refused = await anyio.run_process([cli, "give", "--out", str(out), absent], check=False)
    if refused.returncode == 0:
        raise MachineError(f"give accepted {absent}: {refused.stdout.decode()}")
    one.say("a path the host lacks is refused")
