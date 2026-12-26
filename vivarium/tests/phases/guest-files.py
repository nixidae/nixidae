"""`vm.files` against a real guest's disk, store, `/proc` and mounts."""

from __future__ import annotations

from vivarium_runner import FileKind, MachineError, Machines

TREE = "/var/lib/probe"
SWAPPINESS = "/proc/sys/vm/swappiness"


async def refused(what: str, error: MachineError, why: str) -> None:
    if why not in str(error):
        raise AssertionError(f"{what} says {error}, not {why!r}")


async def test(vms: Machines) -> None:
    files = vms.one.files

    await files.write_text(f"{TREE}/a/file", "one\n", mode=0o640)
    await files.append_text(f"{TREE}/a/file", "two\n")
    if (text := await files.read_text(f"{TREE}/a/file")) != "one\ntwo\n":
        raise AssertionError(f"the file holds {text!r}")
    found = await files.stat(f"{TREE}/a/file")
    if (found["kind"], found["size"], found["mode"], found["uid"]) != (FileKind.FILE, 8, 0o640, 0):
        raise AssertionError(f"stat says {found}")
    await files.make_directory(f"{TREE}/b")
    await files.rename(f"{TREE}/a/file", f"{TREE}/b/moved")
    if (names := await files.names(TREE)) != ("a", "b") or await files.exists(f"{TREE}/a/file"):
        raise AssertionError(f"after the rename: {names}")
    print("[test] a file was written, added to, read back and moved")

    source = await files.resolve("/etc/ssh")
    await files.copy(source, f"{TREE}/copy")
    await files.write_text(f"{TREE}/copy/mine", "")
    await files.set_owner(f"{TREE}/copy", "tester", recursive=True)
    await files.set_mode(f"{TREE}/copy/mine", 0o600)
    tester = await files.stat(f"{TREE}/copy")
    mine = await files.stat(f"{TREE}/copy/mine")
    if tester["uid"] == 0 or (mine["uid"], mine["gid"], mine["mode"]) != (tester["uid"], tester["gid"], 0o600):
        raise AssertionError(f"after set_owner and set_mode: {tester}, {mine}")
    if (group := (await vms.one.succeed("id -gn tester")).stdout) != "users":
        raise AssertionError(f"tester's own group is {group}")
    await files.link(f"{TREE}/link", f"{TREE}/a")
    await files.link(f"{TREE}/link", f"{TREE}/b")
    if (target := await files.read_link(f"{TREE}/link")) != f"{TREE}/b":
        raise AssertionError(f"the link names {target}")
    if (found_links := await files.find(TREE, "l*", kind=FileKind.SYMLINK, depth=1)) != (f"{TREE}/link",):
        raise AssertionError(f"find says {found_links}")
    for what, call in (
        ("an owner nobody is", lambda: files.set_owner(TREE, "no-such-user")),
        ("no-such-place", lambda: files.find("/no-such-place")),
    ):
        try:
            await call()
        except MachineError as error:
            print(f"[test] {what}: {error}")
        else:
            raise AssertionError(f"{what} was taken")
    print("[test] a tree was copied and changed hands, and a link moved")

    try:
        await files.remove(TREE)
    except MachineError as error:
        await refused("removing a full directory", error, "not empty")
    else:
        raise AssertionError("a directory with files went without `recursive`")
    await files.remove(TREE, recursive=True)
    await files.remove(TREE)
    if await files.exists(TREE):
        raise AssertionError(f"{TREE} is there after its removal")
    try:
        await files.stat(TREE)
    except MachineError as error:
        await refused("stat of nothing", error, "No such file")
    else:
        raise AssertionError("stat of nothing returned")
    print("[test] a removal asks for `recursive`, and nothing is no error")

    system = await files.resolve("/run/current-system")
    if system != vms.one.systems.toplevel or await files.read_link("/run/current-system") != system:
        raise AssertionError(f"/run/current-system is {system}, not {vms.one.systems.toplevel}")
    if (await files.stat("/run/current-system", follow=False))["kind"] != FileKind.SYMLINK:
        raise AssertionError("/run/current-system is no symlink without `follow`")
    if (await files.stat("/dev/null"))["kind"] != FileKind.CHARACTER:
        raise AssertionError("/dev/null is no character device")

    await files.write_kernel(SWAPPINESS, "7")
    if (value := (await files.read_text(SWAPPINESS)).strip()) != "7":
        raise AssertionError(f"swappiness is {value} after 7 was written")
    print("[test] a value reached the kernel through /proc")

    proc = await files.mount("/proc")
    if proc is None or proc["filesystem"] != "proc" or "rw" not in proc["options"]:
        raise AssertionError(f"/proc is mounted as {proc}")
    if (none := await files.mount("/etc/nix")) is not None:
        raise AssertionError(f"/etc/nix is a mount: {none}")
    print("[test] /proc is a mount, and a plain directory is none")
