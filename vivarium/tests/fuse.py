#!/usr/bin/env python3
"""A userspace filesystem inside a guest.

Two halves.  The kernel one is /dev/fuse, which allnoconfig leaves out and
the kernel package now asks for.  The userspace one is a mount that reads
back and then goes away.

Both as root and as an ordinary user.  Unprivileged mounting is most of
what FUSE is for, and it takes a different path: root opens /dev/fuse
itself, alice goes through the setuid fusermount3 wrapper.

bindfs is the filesystem under test only in the sense that it is the
smallest real one to hand.  What is being asked is whether the kernel
answers at all.
"""

from __future__ import annotations

import stat

from vivarium_runner import FileKind, Machines


async def test(vms: Machines) -> None:
    vm = vms.node

    device = await vm.files.stat("/dev/fuse")
    assert device["kind"] == FileKind.CHARACTER, device
    print(f"[test] /dev/fuse: {device}")

    await vm.files.make_directory("/mnt")
    await vm.files.write_text("/src/greeting", "hello\n")

    # Root, straight through the device.
    await vm.succeed("bindfs /src /mnt")
    mount = await vm.files.mount("/mnt")
    assert mount is not None, "nothing is mounted on /mnt"
    print(f"[test] root mount: {mount['filesystem']}")
    assert await vm.files.read_text("/mnt/greeting") == "hello\n"
    await vm.succeed("umount /mnt")
    assert not await vm.files.exists("/mnt/greeting"), "/mnt/greeting is there"
    print("[test] root: mounted, read, unmounted")

    # alice, through the wrapper. This is what programs.fuse is switched on
    # for: without it there is no fusermount3 under /run/wrappers, and the
    # mount fails before bindfs ever sees it.
    assert (await vm.files.stat("/run/wrappers/bin/fusermount3"))["mode"] & stat.S_ISUID, "fusermount3 is not setuid"
    await vm.files.make_directory("/home/alice/mnt")
    await vm.files.set_owner("/home/alice/mnt", "alice")

    # --no-allow-other, so this is the private mount FUSE gives by default.
    # bindfs asks for allow_other unless told not to.
    await vm.succeed("su alice -c 'bindfs --no-allow-other /src /home/alice/mnt'")
    mount = await vm.files.mount("/home/alice/mnt")
    assert mount is not None, "nothing is mounted on /home/alice/mnt"
    print(f"[test] alice mount: {mount['filesystem']}")
    await vm.succeed("su alice -c 'grep -q hello /home/alice/mnt/greeting'")

    # And nobody else's.  Root included: this is one of the few things uid 0
    # does not get, and it is the reason allow_other exists.
    await vm.fail("cat /home/alice/mnt/greeting")
    print("[test] alice's private mount is alice's alone, root included")

    await vm.succeed("su alice -c 'fusermount3 -u /home/alice/mnt'")
    assert not await vm.files.exists("/home/alice/mnt/greeting"), "/home/alice/mnt/greeting is there"
    print("[test] alice: mounted, read, unmounted")

    # The other half of that: programs.fuse.userAllowOther is what lets an
    # ordinary user hand the mount to everyone, and fusermount3 refuses the
    # option outright without it.  bindfs asks for it by default, so this is
    # the same command with the flag left off.
    await vm.succeed("su alice -c 'bindfs /src /home/alice/mnt'")
    await vm.succeed("grep -q hello /home/alice/mnt/greeting")
    print("[test] with allow_other, root reads alice's mount")
    await vm.succeed("su alice -c 'fusermount3 -u /home/alice/mnt'")
