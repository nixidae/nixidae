"""Ansible on a NixOS guest configures openSUSE over a segment."""

from __future__ import annotations

from vivarium_runner import Machines

ANSIBLE = (
    "ANSIBLE_HOST_KEY_CHECKING=False ANSIBLE_LOCAL_TEMP=/tmp/ansible "
    "ansible-playbook --private-key /tmp/key -u ansible -i {inventory} {playbook}"
)


async def test(vms: Machines) -> None:
    suse, ctl = vms.suse, vms.ctl
    lab = [(one["address"], one["prefix"]) for one in await suse.net.addresses("lab", family=4)]
    if lab != [("10.9.0.2", 24)]:
        raise AssertionError(f"SUSE's lab interface has {lab}")
    print(f"[test] SUSE named its segment link `lab` and holds {lab[0][0]}, from the seed's network-config")

    await ctl.succeed(f"install -m 0600 {vms.settings['key']} /tmp/key")
    playbook = vms.settings["playbook"]

    done = await ctl.execute(
        ANSIBLE.format(inventory="'suse,' -e ansible_host=10.9.0.99", playbook=playbook), timeout=120
    )
    if done.returncode == 0 or "UNREACHABLE" not in done.stdout:
        raise AssertionError(f"ansible against nothing exited {done.returncode}:\n{done.stdout}\n{done.stderr}")
    print("[test] against an address nobody holds, ansible fails UNREACHABLE")

    out = (
        await ctl.succeed(ANSIBLE.format(inventory="'suse,' -e ansible_host=10.9.0.2", playbook=playbook), timeout=300)
    ).stdout
    recap = next((line for line in out.splitlines() if line.startswith("suse")), out)
    said = (await suse.files.read_text("/etc/vivarium-ansible")).strip()
    if said != "openSUSE Leap 16.0":
        raise AssertionError(f"the playbook wrote {said!r}:\n{out}")
    await suse.succeed("id deploy")
    print(f"[test] the playbook ran on {said}: {' '.join(recap.split())}")
