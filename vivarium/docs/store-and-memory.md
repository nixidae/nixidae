# A guest's store and memory

## The disk and the store view

The root image is almost empty: busybox, an `/init`, and a symlink to the
system's `init`. `/init` mounts the guest's store view over hostfs with a
writable overlay on top, then execs systemd. So a guest costs a sparse
512 MiB ext4 file rather than a copy of its closure. On QEMU and krun
the image is only as large as what it holds (69 MB for `checks.lan`),
because the store keeps no holes: the run's layer over it is
`vivarium.diskSize`, and the root grows to it at boot.

Each guest sees its own closure and nothing else. The runner binds each
path of the closure read-only into a view, and the guest mounts that view as
the lower layer of a writable store. A
`vivarium.hostStore` guest gets the host's `/nix` instead.

The view is all of `/nix`, so that `/nix` is one mount in the guest. A bind
mount is not recursive, and kubelet's volume `subPath` is a plain bind: with
`/nix/store` as a mount of its own, a pod that mounts the node's `/nix` that
way gets an empty store.

In a QEMU, krun or container guest, `fsync` does not wait for the host's disk.
The guest's disk ends with the run, so there is nothing to save from a
power cut. A database therefore commits faster than on a real machine. Set
`vivarium.diskFlush = true` in a guest that measures the disk, or that
tests a timeout a slow disk causes. Paths in `vivarium.persist` are always
flushed. In a krun or container guest that has some, all else is flushed
too. A UML guest always flushes, and so does a krun guest on macOS.

## The guest's own Nix

**A run leaves nothing behind, including when it is killed.** The guest's
disk is unlinked before QEMU starts and handed over as file descriptors,
and virtiofsd is given a socket that was unlinked as soon as it was
connected. So a `SIGKILL`, or closing the terminal, frees the disk with
the process rather than leaving a gigabyte in `/tmp`. Measured: `/tmp` is
unchanged across a full run under UML and under QEMU.

The guest's `/nix/var` is its own, never the host's. Nix inside the guest
knows the paths `vivarium.nixDatabase` covers, and nothing else.

That set is the guest's system and `vivarium.nixDatabase.extraRoots`. The
runner adds `vivarium.lateClosure` once the guest is up, so a path a test
changes often, such as a source tree, does not rebuild the image. The
test's `settings` are data: a store path they name is valid in a guest only
when that guest lists it in `lateClosure`, or a phase calls `add_closure`.

**The database is built with the image, not loaded at boot.** It sits on the
image under `/nix-state`, which is bound onto `/nix/var`, so it is in place
before pid 1 and a guest cannot come up without one. Measured at 612 ms and
256 KB for a minimal guest and 561 ms and 268 KB for a kubeadm control
plane, cached after the first build — small enough that it is on by default.
It is a dump of a closure Nix built, not a read of the host's database, so
nothing about it can be stale.

## The host's whole store, inside the guest

`vivarium.hostStore.enable` makes Nix in the guest see every path on the
host, not just the closure `vivarium.nixDatabase` registered. The guest's
`/nix` is already an overlay of the host's `/nix` under a writable layer,
which is exactly the shape Nix's `local-overlay` store wants, so this is
configuration and no new mount: the host's store below, read-only, and
`/.nix-upper/store` above.

`nix build` then works in there — with `cache.nixos.org`, with Nix's own
sandbox, and writing into the guest's own layer. `store` is the test:

```console
$ nix run --file . internal.store.driver -- --out ./out    # and store.qemu.driver
```

**Only outside the build sandbox, and it cannot be otherwise.** A sandbox
`/nix` holds `store` and nothing else, so there is no host database to
read. `vivarium-host-store.service` says that on the console rather than
letting Nix report a lock file it cannot open, and `store` is not in
`checks` because CI would only ever see that message.

Two measured limits worth knowing before they surprise you:

- **The guest sees the host's store as of its last WAL checkpoint.**
  `read-only=true` opens the database with SQLite's `immutable`
  parameter, which ignores the write-ahead log. A path added on the host
  seconds earlier reads as `is not valid` in the guest. Here that gap was
  100694 paths against 100697.
- **`nix path-info --all` lists the upper layer alone.** The lower store
  answers about a path you name; it cannot be enumerated through the
  overlay.

## What a guest's memory costs the host

Under UML and QEMU, a guest's memory is one sparse file: UML maps an
unlinked temporary file, QEMU a `memory-backend-memfd`. So
`vivarium.memory` is not what the guest costs: the host pays for the
blocks that file has allocated, which start near zero and grow towards
`memory` as the guest touches pages.

**They come back down on their own.** The guest reports the blocks it has
freed and the host punches holes in that file, so what the host pays
follows what the guest is using rather than what it has ever used.
Measured by `memory.py`, one guest at `memory = "1024M"` reading its own
closure and then dropping its page cache:

| | UML | QEMU |
| --- | --- | --- |
| at boot | 149M | 349M |
| after the read | 553M | 782M |
| after `drop_caches`, within seconds | 148M | 404M |

Nothing was asked of the guest for that last row. `vm.memory.host_kib()`
is the number, and it is the only way to see it: no figure inside the
guest can tell you what the host is still paying for.

What a test still has a lever for is the guest's own memory:

```python
await vm.memory.drop_caches()  # free the page cache, which is most of it
await vm.memory.shrink("256M")  # take memory away from the guest, now
await vm.memory.grow("256M")  # and give it back, never past its mem=
```

`shrink` takes pages that are already free, so `drop_caches` comes first
and `vm.memory.info()` is how you see what moved. After reporting has run
there is little left for it to return to the host — what it still does is
squeeze the guest, which is how a test makes one run short of memory on
purpose. Measured of 256M asked for: UML gave up 256M and returned all of
it, QEMU gave up 220M and returned 165M.

**The cache the guest drops is worth less here than on a real machine.** A
miss on a store file is a host `read()` that hits the host's own page
cache — a memcpy, not disk I/O. Measured on one guest, host cache hot:
1.3-1.5 GB/s for a miss against 5.1-6.5 GB/s for a hit. A smaller
`memory` therefore costs memcpys, not seeks.

**A krun guest does not copy the store at all.** Its store is mapped from
the host's page cache, so the same read costs the guest no cache and the
host almost nothing. Measured by `memory.krun` at `memory = "1024M"`: 315M
at boot, 362M after reading the closure, with the guest's `Cached` at 93M
throughout. Three guests reading the same closure cost the host 980 MiB
under `krun` and 2459 MiB under `qemu` (nixidae/nixidae#1077). Its RAM is
anonymous memory, so `vm.memory.host_kib()` there is the process's PSS, the
mapped store pages included.

**A krun guest gives cold cache back unasked.** libkrun's balloon takes
free page reports but cannot inflate, so the host cannot ask for memory.
Instead `vivarium.reclaim` (on by default under `krun`) runs the kernel's
DAMON_RECLAIM in the guest, which reclaims what nothing touched for
`minAge` seconds; free page reporting then returns it. Measured by
`reclaim` at `minAge = 10`: after a 400 MB fill from the guest's disk, the
host fell from 731M to 412M 12 seconds later, with nothing dropping
caches. With `reclaim.enable = false`, the guest still held 494M of cache
and the host 730M after 120 seconds. On a three-node `k8s` run, peak PSS
of the guest processes was 2250 MiB under `krun` and 3347 MiB under
`qemu`.

Different machinery under each backend, and a test never sees which.
QEMU gets `virtio-balloon-pci,free-page-reporting=on` and its monitor;
UML gets neither, because `virtio_uml` is a vhost-user transport with no
balloon backend to speak to, so it reports through `madvise(MADV_REMOVE)`
(a patch in `pkgs/uml-kernel`) and balloons through its management
console (`CONFIG_MCONSOLE`, `uml_dir=`, `umid=`).

Both guests are told to report at order 5, 128 KiB. The default is
`pageblock_order` — 4 MiB under UML, which has no huge pages, and 2 MiB
under QEMU — and a guest that has just dropped its page cache holds most
of its free memory in smaller pieces than that. Measured on QEMU at the
default: 254M of 552M came back, against 378M at order 5.
