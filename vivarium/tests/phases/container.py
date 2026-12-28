#!/usr/bin/env python3
"""A guest as a rootless container: systemd up, and a service as nobody.

`systemd-detect-virt` answers `container-other` under crun, which proves
this is not a UML or a QEMU guest. The `nobody` service is the part that
needs a range of ids: with root alone mapped it fails at the GROUP step.

The same script runs by hand and in the `uid-range` sandbox. The
sandbox's store is one bind per input, so the guest's store is read-only
there. Each part says when it is skipped, so a sandboxed pass never reads
as a full one.
"""

from __future__ import annotations

import socket
from pathlib import Path

from vivarium_runner import Machine, Machines
from vivarium_runner.container import link_fails, store_is_one_mount


async def test(vms: Machines) -> None:
    one = vms.one
    kind = (await one.execute("systemd-detect-virt --container")).stdout.strip()
    print(f"[test] systemd-detect-virt: {kind}")
    if kind in ("none", ""):
        raise AssertionError(f"expected a container, got {kind!r}")

    assert (await one.succeed("hostname")).stdout == "one"
    await one.units.wait("multi-user.target")
    if failed := (await one.system_state())["failed"]:
        raise AssertionError(f"failed units: {failed}")

    who = (await one.succeed("runuser -u nobody -- id -u")).stdout
    if who.strip() != "65534":
        raise AssertionError(f"nobody runs as {who.strip()}")
    print("[test] systemd is up, nothing failed, and nobody is 65534")

    # /tmp is on a disk, not in host memory (nixidae/nixidae#1258), and
    # every user may write there.
    fstype = (await one.succeed("stat -f -c %T /tmp")).stdout.strip()
    if fstype == "tmpfs":
        raise AssertionError("/tmp is a tmpfs")
    if (mode := (await one.files.stat("/tmp"))["mode"]) != 0o1777:
        raise AssertionError(f"/tmp has mode {mode:o}")
    await one.succeed("runuser -u nobody -- touch /tmp/by-nobody")
    print(f"[test] /tmp is {fstype}, mode 1777, and nobody writes there")

    # `vivarium.diskFlush` is off: the answer comes before the kernel reads
    # the descriptor, so one that is not open is no error.
    await one.succeed("python3 -c 'import os; os.fsync(999); os.fdatasync(999)'")
    print("[test] fsync and fdatasync are answered with no flush")

    # What a login shell gets, as on the other backends. `daemon` here made
    # a user's own `nix daemon` connect to itself.
    remote = (await one.succeed("bash -lc 'echo $NIX_REMOTE'")).stdout.strip()
    if remote != "auto":
        raise AssertionError(f"a login shell has NIX_REMOTE={remote!r}, expected 'auto'")
    print("[test] NIX_REMOTE is auto, as on the other backends")

    # A user's ssh reads the system config, and refuses an included file
    # owned by neither root nor that user. The store reads as uid 65534 in
    # a rootless container, so nothing it includes may come from the store.
    # Not `nobody`: 65534 is nobody, the one user the store belongs to.
    done = await one.execute("runuser -u sshd -- ssh -G localhost >/dev/null")
    if done.returncode != 0:
        raise AssertionError(f"a user's ssh refuses the system config:\n{done.stderr}")
    print("[test] a user's ssh reads the system config")

    await _store_mounts_outlive_shutdown(one)

    # What the host pays, as for the other backends: the processes' PSS,
    # since a container has no memory file.
    kib = one.memory.host_kib()
    if kib <= 0:
        raise AssertionError(f"the host pays {kib} KiB for a running guest")
    print(f"[test] the host pays {kib // 1024} MiB for this guest")

    if store_is_one_mount("/nix"):
        await _writable_store(one)
    else:
        print("[test] skipped: a writable store (this store is one bind per input)")

    # The runner's own answer, so the phase and the launcher cannot disagree.
    if await link_fails() is None:
        await _uplink(one)
    else:
        print("[test] skipped: the uplink and forwards (no veth pair here)")


async def _store_mounts_outlive_shutdown(one: Machine) -> None:
    # systemd runs one `umount` for each mount unit that conflicts with
    # umount.target, all at once.
    shown = (await one.succeed("systemctl show --property=Id --property=Conflicts 'nix-store-*.mount'")).stdout
    units = [block for block in shown.split("\n\n") if block.strip()]
    if not units:
        raise AssertionError("the guest's store has no mount units, so this proves nothing")
    if stopped := [block for block in units if "umount.target" in block]:
        raise AssertionError(f"shutdown runs umount for {len(stopped)} of {len(units)} store paths:\n{stopped[0]}")
    print(f"[test] shutdown leaves the guest's {len(units)} store mounts to the kernel")


async def _writable_store(one: Machine) -> None:
    # The guest adds a path, and the host's store does not get it.
    added = (await one.succeed("echo from-the-guest > /tmp/f && nix-store --add /tmp/f 2>/dev/null")).stdout.strip()
    await one.succeed(f"nix-store --verify-path {added}")
    if Path(added).exists():
        raise AssertionError(f"{added} reached the host's store")
    print(f"[test] the guest added {added} to its own store")

    # A build in the guest's own Nix sandbox: a user namespace inside the
    # container's, which the host allows (measured before building this).
    built = (
        await one.succeed(
            "nix-build --no-out-link --option sandbox true -E "
            '\'derivation { name = "in-the-guest"; system = builtins.currentSystem;'
            ' builder = "/bin/sh"; args = [ "-c" "echo built > $out" ]; }\''
            # The agent returns stderr after stdout; the path is stdout.
            " 2>/dev/null"
        )
    ).stdout.strip()
    if (await one.files.read_text(built)).strip() != "built":
        raise AssertionError(f"{built} does not hold what the builder wrote")
    print(f"[test] the guest built {built} in its own sandbox")


async def _uplink(one: Machine) -> None:
    # The relay gives vec0 the address it gives the other backends, and
    # the egress's DNS forwarder answers.
    await one.net.wait_address(str(one.uplink_ip), "vec0", timeout=10)
    print(f"[test] vec0: {one.uplink_ip}")
    assert await one.net.lookup("localhost"), "localhost has no address"

    # A forward: the host reaches the guest's sshd through the egress.
    host, _, port = one.reachable(one.spec.ssh_port)[0].rpartition(":")
    with socket.create_connection((host, int(port)), timeout=10) as conn:
        banner = conn.recv(64)
    if not banner.startswith(b"SSH-"):
        raise AssertionError(f"{host}:{port} answered {banner!r}, not sshd")
    print(f"[test] the host reaches sshd at {host}:{port}")
