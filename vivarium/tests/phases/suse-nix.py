"""openSUSE with a writable /nix; see `suse-nix` in default.nix.

Nix in the guest opens a local store, knows the paths the guest booted
with and the paths the runner registered after boot, and adds a path of
its own. A collection deletes that unrooted path and keeps the agent:
the agent answers after it.
"""

from __future__ import annotations

from vivarium_runner import FileKind, Machines


async def test(vms: Machines) -> None:
    suse = vms.suse
    # No nixbld group on the image, so no build users.
    nix = f"NIX_CONFIG='build-users-group =' {vms.settings['nix']}"
    nix_path = vms.settings["nix"]
    pid = (await suse.succeed("systemctl show -p MainPID --value vivarium-agent")).stdout.strip()
    agent = await suse.files.resolve(f"/proc/{pid}/exe")
    assert agent.startswith("/nix/store/"), agent

    valid = (await suse.succeed(f"{nix}/bin/nix-store --check-validity {nix_path} && echo valid")).stdout
    assert valid.strip() == "valid", valid
    print("[test] Nix on openSUSE opens a local store that knows its own closure")

    hello = vms.settings["hello"]
    late = (await suse.succeed(f"{nix}/bin/nix-store --check-validity {hello} && echo valid")).stdout
    assert late.strip() == "valid", late
    print("[test] the store knows a path the runner registered after boot")

    added = (await suse.succeed(f"echo garbage > /tmp/g && {nix}/bin/nix-store --add /tmp/g")).stdout.strip()
    assert (await suse.files.stat(added))["kind"] == FileKind.FILE
    print(f"[test] the guest adds {added} to its store")

    # The agent's units are the second root, and no process holds them
    # open, so only their root keeps them: drop it, and they go.
    roots = "/nix/var/nix/gcroots/vivarium"
    units = await suse.files.read_link(f"{roots}/2")
    await suse.files.remove(f"{roots}/2")
    await suse.succeed(f"{nix}/bin/nix-store --gc")
    assert not await suse.files.exists(added), f"{added} is there"
    assert not await suse.files.exists(units), f"{units} is there"
    await suse.succeed(f"for r in {roots}/*; do test -e $(readlink $r); done")
    assert await suse.files.exists(agent), f"{agent} is not there"
    release = (await suse.succeed(". /etc/os-release && echo $ID")).stdout
    assert release.strip() == "opensuse-leap", release
    print("[test] a collection deleted the unrooted paths, kept every rooted one, and the agent still answers")
