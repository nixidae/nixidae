# Backends

`mkTest` takes `backend`, and a node may override `vivarium.backend` for
itself. The phases and the guests' configuration do not change: the same
files run as `checks.lan` and as `checks.lan.qemu`.

|  | `uml` (default) | `qemu` | `krun` | `container` |
| --- | --- | --- | --- | --- |
| needs | user namespaces | `/dev/kvm` | `/dev/kvm` | 65536 subordinate ids, a cgroup it may delegate |
| processors | one; `vivarium.cpus` with `vivarium.uml.smp` | the host's cores (`vivarium.cpus`) | the host's cores (`vivarium.cpus`) | the host's |
| kernel | built for `ARCH=um`, all built in | the guest's NixOS kernel, with an initrd | the same as `qemu` | the host's |
| the store | hostfs | virtiofs | virtiofs with a DAX window | a bind mount |
| default RAM | 256M | 512M | the host's free memory, as a ceiling | no fixed size |
| screen, `shrink`, `grow` | `shrink`, `grow` | all three | none | none |
| `fsync` waits for the host's disk | yes | with `vivarium.diskFlush` | yes | with `vivarium.diskFlush` |

`krun` is a libkrun microVM booting `qemu`'s kernel, initrd and disk. Its
virtio-fs runs inside the guest's own process and maps the host's page
cache of the store into the guest, so a guest keeps no copy of the store
pages it reads. libkrun is 2.0 from the `nixidae` branch of
nixidae/libkrun: libkrun main with vivarium's changes as commits on top
(`pkgs/libkrun`). A guest runs as `vivarium-krun`
(`pkgs/krun-launch`), a C program over libkrun 2.0's builder API.

A krun guest has no bind-mount store view. libkrun shares the host's
`/nix` read-only with the guest's closure as an allowlist
(`krun_fs_device_set_allowlist_file`): a directory above a listed path shows only what leads to one.
Measured by `store-view`: the guest saw 473 store entries of the host's
386453. `add_closure` appends to the list, and libkrun reads it again on
a miss.

A test that waits for a link checks for its address, not for its state.
UML's vector driver reports no carrier, so `ip` says `UNKNOWN` on an
interface that carries traffic.

The host side is the same for each backend, so one segment can hold guests
of several. A segment is a `SOCK_SEQPACKET` socketpair from `net.py`. UML
takes the fd as `vec1:transport=fd` and QEMU takes it as
`dgram,local.type=fd`. Both send and receive whole frames on the fd.

Three things to know about the QEMU guest:

- **`accel=kvm`, never `accel=kvm:tcg`.** The fallback is silent and about
  ten times slower, so a builder that lost KVM would look like a slow day
  rather than a broken one. The test derivation asks the daemon for the
  `kvm` feature, so a builder without it refuses the build instead.
- **virtiofsd runs with `--sandbox namespace`.** Each has a mount namespace
  that holds the directory it serves and nothing else of the host. It needs
  the user namespace that every run needs. A store path added to a running
  guest reaches it because the store view is a shared mount.
- **virtiofsd runs with `--no-announce-submounts`.** NixOS binds
  `/nix/store` onto itself, so `store` is a submount of the shared
  directory. Announced, the guest makes it an automount dentry, and
  overlayfs refuses one as a lower layer (`ovl_dentry_weird`). Every lookup
  under `/nix/store` then fails with `EREMOTE` — which reads as `Object is
  remote`, on a store the guest can list one directory above. The cost of
  turning it off is that the guest sees one inode number space across what
  were two host filesystems, which cannot collide while `/nix/store` is a
  bind of `/nix`.

`checks.<test>` runs the test on its default backend, UML, and
`checks.<test>.qemu` runs it on QEMU. A CI job runs the `.qemu` variant
unless `ci/workflows.nix` names another backend: a QEMU guest does not
wait on the UML kernel build. The runners open `/dev/kvm` to the
sandbox. A `.qemu` derivation asks the daemon for the `kvm` feature, so
a builder without it refuses the build. It does not fail the test.

## Where each backend and uplink runs

A run starts in one of two ways. **By hand** is a `.driver` or
`vivarium run`, as the user who runs it. **In a build** is
`nix build` of a check: the attempt derivation, in the daemon's sandbox,
with no network. A cell says "yes" only where a check passed that way.
Each other cell names what stops the run.

| backend | Linux, by hand | Linux, in a build | macOS, by hand | macOS, in a build |
| --- | --- | --- | --- | --- |
| `uml` | yes, needs nothing | yes, asks for no feature | no: UML is Linux | no |
| `qemu` | `/dev/kvm` | `kvm`, and `uid-range` for a NixOS guest | no: `accel=kvm` only | no |
| `krun` | `/dev/kvm` | `kvm`, and `uid-range` for a NixOS guest | yes, on HVF (an M-series Mac) | `apple-virt`; not measured |
| `container` | a user namespace, 65536 subordinate ids, a delegable cgroup (`container.probe()`) | `uid-range` | no | no |

**No check has run in a build on macOS yet.** There a krun check asks
the daemon for `apple-virt`, which Nix offers on a Mac that can run
virtual machines, and the attempt may bind 127.0.0.1. Every macOS
result here comes from a run by hand (nixidae/nixidae#1163).

GitHub's hosted macOS runners cannot run a krun guest. Measured on
2026-11-18 (`macos-15`, `macos-26`, `macos-latest`): each runner is an
`Apple M1 (Virtual)` machine, the macOS 26 runners report
`kern.hv_support: 0`, and Nix there offers no `apple-virt`. A macOS job
needs a self-hosted runner on a Mac.

The uplink is the guest's `vec0` (`vivarium.uplink.proxy`):

| uplink | backends | Linux, by hand | Linux, in a build | macOS, by hand |
| --- | --- | --- | --- | --- |
| `vsock` | `uml`, `qemu`, `krun`; two unix sockets on `container` | yes | yes (`lan-vsock` on `uml`, `krun` and `container`) | yes (`lan-vsock`, `forward-vsock`) |
| `router` | guests on any backend; the router on `uml`, `qemu` or `krun` | yes | yes (`router`, `lan-router`, `forward-router`) | yes, a krun router |
| `uplink.segment` | any | yes | yes (`oob`, `oob-uml`, `oob.krun`, `oob.container`) | not measured |

What a guest gets when its run sets nothing:

- A NixOS or dinix guest: `vsock`.
- Any other guest: `router`. A run with `router.enable = false`
  and such a guest fails to evaluate, unless the guest has no uplink or
  sets `uplink.segment`.
- A run gets a router when one of its guests asks for one
  (`vivarium.uplink.wantsRouter`), and then every guest of the run goes
  behind it. A cloud image (`vivarium.kinds.image`), RouterOS, VyOS and
  SONiC ask, unless `uplink.segment` puts their uplink elsewhere;
  `checks.suse`, `checks.routeros-router`, `checks.vyos-router` and
  `checks.sonic-router` measure them. An appliance with an uplink asks
  too (`checks.appliance`).
- On macOS, a krun run gets a router. With `router.enable = false`, each
  guest takes `vsock`.

A run by hand reaches the internet; a run in a build does not
([Run with no internet](guides/run-a-test.md#run-with-no-internet)). A container guest's `vsock` uplink
needs the host to load nftables' tproxy and socket modules on demand
(nixidae/nixidae#1524).

## What a segment carries

`checks.iperf` and `checks.iperf.qemu` are the same two guests on the same segment,
at a 65000-byte MTU, inside the build sandbox. One run at a time,
alternating, on an idle host:

| | run 1 | run 2 |
| --- | --- | --- |
| `uml`, 1 cpu | 25.80 / 25.22 | 25.18 / 25.40 |
| `qemu`, 1 cpu | 31.33 / 30.54 | 30.72 / 30.70 |
| `qemu`, 2 cpus | 33.69 / 34.37 | — |

Gbit/s, server→client / client→server.

`krun` on another day and host, beside `qemu` on that same host: 8.20 /
8.53 for `krun` against 53.80 / 54.89 for `qemu`, one processor each.
libkrun's segment path is about six times slower.

Two things worth keeping:

- **QEMU is about 20% faster on one processor**, before any parallelism.
  The segment is the same socketpair either way, so this is the guest's
  own cost, not the switch's.
- **A second processor helps here and hurts under UML.** `vivarium.cpus =
  2` is worth about 11% on QEMU. Under UML two vCPUs measured *slower*
  than one on this same test — the cross-CPU work costs more than the
  parallelism buys. Do not carry a conclusion from one backend to the
  other.

Compare runs only back to back. A guest is a process either way and a busy
host halves both numbers: run these two concurrently rather than one at a
time and they read 21.78 and 26.87 instead.

## Limits

- A UML guest needs an x86_64 Linux host.
- Under UML: no nested virtualisation, no KVM inside a guest, no real
  block devices.
- A UML guest is single-CPU unless it sets `vivarium.uml.smp = true`,
  which builds an SMP kernel and passes `ncpus=` from `vivarium.cpus`.
  SMP needs the seccomp userspace. Measured on 7.2.9: an SMP kernel at
  one processor is about 2x slower on fork+exec, page faults and stat,
  and 4 processors run 4 parallel jobs about 3x faster; two vCPUs were
  *slower* than one on the iperf test. Evaluation warns when a UML guest
  sets `cpus` without `uml.smp`. `vivarium.uml.speed.enable` builds the
  kernel with an out-of-tree patch (handoff spin, fault-around; boot
  switches `uml.speed.spin` and `uml.speed.prefault`): systemd's
  userspace boot 6.56 s → 4.98 s (nixidae/nixidae#1412); `checks.uml-speed`
  boots both, by hand. A QEMU or krun guest takes `vivarium.cpus`: by default
  every core the run may use (`NIX_BUILD_CORES` in a build), counted when
  the guest starts. `{ scale = 0.5; }` is half; each guest sets its own.
  `vivarium run --cpus [GUEST=]N` or `--cpu-scale [GUEST=]S` (MCP `start`:
  `cpus`, `cpu_scale`, a number or `{"db": 8}`) replaces it for one run:
  one guest, or every guest not named.
