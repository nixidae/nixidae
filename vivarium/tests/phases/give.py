"""`vivarium give` against this run: a store path the host has and the
guest was not booted with becomes valid in the guest, with no switch,
and the host's store refuses to delete it while the guest is up.

Run by hand, not in the sandbox: `give` reads the host's store through
its daemon, which a build has none of. See `internal.give`.
"""

from __future__ import annotations

import json
import uuid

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

    if await one.files.exists(path):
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

    # A path of this run alone, deleted together with the closureInfo that
    # refers to it: only what the run holds open can keep the two.
    source = vms.artifacts / "given"
    source.write_text(uuid.uuid4().hex)
    nix_store = f"{vms.settings['nix']}/bin/nix-store"
    only = (await anyio.run_process([nix_store, "--add", str(source)])).stdout.decode().strip()
    both = (await give(only))["one"]
    deleted = await anyio.run_process([nix_store, "--delete", *both], check=False)
    if deleted.returncode == 0:
        raise MachineError(f"the host's store deleted {only} under the guest")
    said = deleted.stderr.decode(errors="replace").strip()
    if await one.files.read_text(only) != source.read_text():
        raise MachineError(f"{only} is damaged in the guest: {said}")
    one.say(f"the host keeps it while the guest is up: {said}")
