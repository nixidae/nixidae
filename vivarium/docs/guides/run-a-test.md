# Run a test

The examples use a test named `mine` in `default.nix`. Replace the name
with your test's. [Getting started](../getting-started.md) writes a first
test.

`mkTest` returns a derivation, and the derivation has attributes. Each
attribute is one way to run the same test.

| Attribute | What it does |
| --- | --- |
| the derivation | Runs in the Nix sandbox. Fails the build if the test fails. This is what CI builds. |
| `.driver` | Runs by hand, with no sandbox. Runs every phase that does not depend on a failed one, then exits 1. |
| `.driverDebug` | Runs by hand, and pauses at the first failure with the guests still up. |
| `.driverInteractive` | Runs by hand, and gives you a Python prompt before the first phase. |
| `.up` | Runs by hand, and keeps the guests up after the last phase. See [](environments.md). |
| `.phases` | Lists the phases in order, and boots nothing. |
| `.uml`, `.qemu`, `.krun`, `.container` | The same test with every guest on that [backend](../backends.md). |
| `.unsandboxed` | The same check, for a builder that runs it without a sandbox. See [below](#run-on-a-builder-without-a-sandbox). |
| `.extend { modules = [ ... ]; }` | The same test with more modules. |
| `.nodes`, `.config` | The evaluated guests and the evaluated test. |

## Run in the sandbox or by hand
```console
$ nix build --file . mine                          # in the sandbox, as CI runs it
$ nix run --file . mine.driver -- --out ./out      # by hand, output in ./out
$ nix run --file . mine.driverDebug -- --out ./out # by hand, pause at the first failure
```

A sandboxed verdict is a store path, and Nix reuses it for the same
inputs. A pass can come from the store or from a cache. A failure comes
from the store of this machine only: on another machine, the guests boot
again. To take failures from a cache too:

- for one test, set `cacheFailures = true` in the test;
- for every test of one command, set `VIVARIUM_CACHE_FAILURES=1`. `0`
  turns it off for every test. Both change the test's store paths, so a
  cache answers, for a pass too, only if the machine that filled it used
  the same value;
- for a failure that is in the cache already, give Nix
  `--option always-allow-substitutes true`. It changes no store path.

### Measure again

The same inputs give the same store path, so a second build of a test
boots nothing. To run it again, set `VIVARIUM_REPEAT` to a value that you
did not use before:

```console
$ VIVARIUM_REPEAT=2 nix build --file . mine --out-link run-2
$ VIVARIUM_REPEAT=3 nix build --file . mine --out-link run-3
$ jq .total_seconds run-*/report.json
```

The value changes the store path of the run and nothing in the run. Each
run stays in the store, on a remote builder too, and the same value gives
you the same run back. A failed run is at
`VIVARIUM_REPEAT=2 nix eval --raw --file . mine.attempt`.

### Send the run to another machine

A run prefers the machine that asks for it, because its timings are that
machine's. `VIVARIUM_FEATURES` adds system features that the run asks
for, with commas between them. A run that asks for a feature that your
machine does not offer goes to a builder that offers it:

```console
$ VIVARIUM_FEATURES=my-kvm-pool nix build --file . mine.qemu
```

Both variables also need an evaluation that is not pure, and both change
the test's store paths.

### Limit the whole run

A run has no time limit unless you set one. Set it for a test that can
hang on a machine you pay for:

- in the test, `timeout = 1800;`, in seconds;
- for one run by hand, `--timeout 1800`; `0` is no limit;
- for the sandboxed runs of one command, `VIVARIUM_TIMEOUT=1800`. It
  changes the test's store paths, so a pass under another limit does not
  answer.

The limit counts the guests' boot and every phase. Time at a pause, or
at `ready` in an environment, does not count.

At the limit the guests go down and the evidence stays. The verdict is
`timed out`, and the run exits 8. The phase that ran is `interrupted`,
not `failed`. If a phase blocks and never returns, a watchdog ends the run
60 seconds later, with the same verdict.

Give the build a longer limit than the run, such as Nix's
`--option timeout`: Nix deletes the output of a build that it stops, and
the evidence with it. Leave at least 5 minutes.

A phase can have [a limit of its own](write-phases.md).

### Run on a builder without a sandbox

`.unsandboxed` is the same check, and its run has no build sandbox. The
run can then reach the network, as a run by hand can. Use it for a test
that cannot run in the sandbox. The sandboxed check stays the default,
and CI builds that one.

```console
$ nix build --file . mine.qemu.unsandboxed --builders '<a builder that offers unsandboxed>'
```

- The run asks for the system feature `unsandboxed`. No machine offers it
  unless its owner sets it, so the run never starts on your own machine by
  accident. The builder also needs `sandbox = relaxed` or `sandbox =
  false`, unprivileged user namespaces, and `/dev/kvm` for a QEMU or krun
  guest. pynixd can
  [rent such a machine for each run](https://nixidae.org/pynixd/guides/cloud-builders.html#run-tests-that-cannot-run-in-the-sandbox).
- It runs UML, QEMU and krun guests. It refuses a container guest, which
  needs 65536 ids and a cgroup.
- It has a limit of 3600 seconds, because it holds a machine that somebody
  pays for. The test's `timeout` or `VIVARIUM_TIMEOUT` replaces it. The
  builder's own limit must be at least 5 minutes longer.
- The evidence is the same, in `result/` and `.attempt`. Your machine
  builds the check itself, and it holds only links to what the builder
  sent.

### Reach a run by hand

A run by hand prints the commands that reach it, before the first
phase and again at each pause:

```
[vivarium] wait for a pause or the verdict (exits 4 at a pause): /nix/store/…/bin/vivarium-runner monitor /home/me/out --quiet
[vivarium] run Python against the guests: /nix/store/…/bin/vivarium-runner ctl --out /home/me/out exec 'print(list(vms))'
[vivarium] run a file's `async def test(vms)`: /nix/store/…/bin/vivarium-runner ctl --out /home/me/out inject ./check.py
[vivarium] each phase's state: /nix/store/…/bin/vivarium-runner ctl --out /home/me/out state
[vivarium] resume a paused run: /nix/store/…/bin/vivarium-runner ctl --out /home/me/out continue
[vivarium] end the run; at ready, with its verdict: /nix/store/…/bin/vivarium-runner ctl --out /home/me/out stop
```

A run the `vivarium` CLI started also prints a `reload` line and a
`switch` line for its first guest, and names `vivarium` in place of
`vivarium-runner`.

Copy a line as it is. The paths are absolute, so the command works from
any directory and needs nothing on `PATH`. `<out>/run.json` holds the same
lines.

A run always cleans up, even when you kill it. SIGTERM powers the guests
off first. `--keep` leaves the run's temporary directory for you to look
at.

## Run by name with the `vivarium` CLI

```console
$ vivarium run mine --out ./out          # evaluate, build and run `mine.driver`
$ vivarium phases mine                   # what would run, in order
$ vivarium run mine --out ./out -- -k x  # words after `--` go to each pytest phase
```

`vivarium` is in `packages.vivarium`. `nix run --file . packages.vivarium --`
in a checkout of vivarium runs it, and a project that runs vivarium tests
puts it in its dev shell. It evaluates the attribute itself, so it can also
[evaluate a run again](debug-a-run.md) while the guests are up. `vivarium
run` takes the options of the driver, and `--file` for a project in another
directory. [](../command.md) lists every command.

## Run one phase

```console
$ nix run --file . mine.driver -- --out ./out --only check
```

`check` runs with the phases in its `after`, and theirs, in order. A
phase after `check` does not run, `always` or not.

Only the guests those phases name boot, each as its first phase starts,
with the guests they name in `vivarium.requires`. The `boot` recipe takes
the guests of the phases after it. A full run boots every guest first,
because a phase may reach a peer it names nowhere.

The rest are **deselected**, which is a different thing from skipped:
nobody wanted their answers, so the run still exits 0. Only a caller can
deselect. The sandboxed check passes no `--only`, so CI cannot go green
by running a subset.

## Run with no internet

```console
$ nix run --file . mine.driver -- --out ./out --offline
```

A sandboxed check has no network. A run by hand on a connected host has
one: its guests resolve names and reach a cache, so a test can pass by hand
and fail as a check.

`--offline` gives the run a network namespace with only `lo`, and binds
the egress's outbound sockets to loopback. The guest keeps its address, and
`vivarium ctl` still reaches it. The forwards are in that namespace too, so
the host cannot reach the addresses in `access.json`.

## Choose what reaches the terminal

By default a run prints its phases and what they print, and not the
guests' consoles. Every console line is in `console/<guest>.log`, and when
a phase fails the run prints the last 20 lines of each guest.

```console
$ nix run --file . mine.driver -- --out ./out        # phases and what they print
$ nix run --file . mine.driver -- --out ./out -v     # plus every command sent to a guest
$ nix run --file . mine.driver -- --out ./out -vv    # plus the guests' consoles
$ nix run --file . mine.driver -- --out ./out -q     # failures and the verdict only
```

The `log` file keeps everything, whatever these flags say.

## Wait for a run

```console
$ nix run --file . mine.driverDebug -- --out ./out > run.log 2>&1 &
$ vivarium monitor ./out --quiet
```

Start the monitor together with the run. It waits for the run to start,
for up to 30 minutes (`--wait SECONDS`), because the driver first
evaluates and builds the test.

The monitor prints one line for each pause, failure and verdict. Then
it exits: with 0 when the run passed, 1 when it failed, and 4 when it is
paused. [Exit statuses](../run-output.md#exit-statuses) has the others.

Start it in the background. When it exits, look at the exit code. After
you resume a paused run, start the monitor again. It does not stop again
for a pause that already ended.

With `--through-pauses`, the monitor prints a pause and runs on until
the verdict. Without `--quiet`, it also prints each phase that starts or
passes.

## Find out what went wrong

`vivarium logs` prints a run's events as its `log` file shows them. It
takes an environment's name, a run's `--out` or its id, and works on a
live run, a stopped environment and a kept `.attempt` output:

```console
$ vivarium logs k8s-lb --guest cp --unit kubelet -n 20   # the last 20 kubelet lines on cp
$ vivarium logs k8s-lb --kind phase_finished --kind error
$ vivarium logs k8s-lb -f --guest client                 # then each new one, until the run ends
```

`--guest`, `--unit` (`kubelet`, `kubelet.service` or a syslog
identifier), `--kind`, `--phase`, `--case` and `--grep TEXT` narrow; a
filter given twice matches either value. `--json` prints each event's
line from `events.jsonl`. `--follow` reads new events until the run's
process ends. With no `events.jsonl` it exits 3.

The same with `jq`:

```console
$ jq -r 'select(.kind=="phase_finished") | "\(.phase)\t\(.data.state)"' out/events.jsonl
$ jq -c 'select(.kind=="journal" and .data.priority <= 3)' out/events.jsonl   # every error, every guest
$ less out/console/one.log                                                     # one guest's console
```

[](../run-output.md) lists every file a run writes.

## Find where the time went

Every run writes `report.json`. A check has it in its output:

```console
$ nix build --file . checks.lan --out-link result
$ jq '{total_seconds, boot_seconds, waiting_seconds}' result/report.json
{ "total_seconds": 9.106, "boot_seconds": 6.726, "waiting_seconds": 0.04 }
```

A run by hand writes the same file into its `--out` directory:

```console
$ nix run --file . checks.lan.driver -- --out ./out && jq .total_seconds out/report.json
```

Either way the file holds each guest's launch and boot time, every round
trip to a guest with its duration, the poll loops as single steps, the
parts of the teardown, the twenty slowest steps and a per-command total.
Two things to know reading it:

- **A step can contain other steps.** A `wait` step contains the `rpc`
  steps inside it: a poll loop is many round trips and the sleeps between
  them. A `boot` step contains the guest's `launch`. So do not add the
  kinds together; `recorded_seconds` counts each second once.
- **A failing run writes one too.**

In a small test most of the time is the boot: 6.7 s of the 9.1 s above.

## Run on macOS

[Where each backend and uplink runs](../backends.md#where-each-backend-and-uplink-runs)
says what runs on macOS and on Linux, by hand and in a build.

A Mac runs krun guests behind a router guest: on macOS, a run that
leaves `router.enable` null gets one. A run that sets `router.enable = false` gives each
guest a vsock uplink of its own instead. The guests are Linux on the
Mac's processor, so a Linux builder for that system must be in
`/etc/nix/machines`.

```console
$ nix run --file . mine.krun.driver -- --out ./out
```

A run killed with SIGKILL leaves its guests up (nixidae/nixidae#1415).
