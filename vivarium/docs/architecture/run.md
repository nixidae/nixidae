# The run: from `vivarium-runner run` to the exit status

`vivarium-runner run --spec SPEC --out OUT` is one process. It reads the
spec, boots the guests, runs the phases, writes the evidence to `--out`
and exits with a status from `vivarium/exits.py`. This page follows that
process. [Guests](guests.md) tells how one guest boots and how the
guests reach each other.

```{graphviz} run.dot
```

## Before the event loop

`main` in `vivarium/cli.py` does three things before it starts anyio:

1. **The namespace.** `namespace.enter` runs the program again with
   `unshare`, as root of a new user namespace with a private mount
   namespace. A guest's store view is a set of bind mounts, and a bind
   mount needs that. `--offline` also gives the run a network namespace
   that holds only `lo`, which is what a build sandbox gives.
2. **The run root.** Before the re-exec, `namespace.enter` makes the run
   root, a directory for everything the run writes outside `--out`, and
   points `TMPDIR` at it. `runroot.spawn_cleaner` forks a cleaner in a
   session of its own. The cleaner waits on the runner's pidfd and
   removes the root when the runner exits, also after SIGKILL.
   `runroot.reap` removes the roots of earlier runs whose runner and
   cleaner are both gone.
3. **The lock on `--out`.** `liveness.hold` locks `--out`, so a second
   run into the same directory fails at once. The `vivarium` CLI takes
   the same lock before it evaluates and passes it down
   (`liveness.hand_down`).

## The task tree

`run` reads the spec (`Spec.read`), makes the `Session` and marks the
phases that `--only` leaves out as `deselected` (`Session.deselect`).
Then it starts one task group. Everything after this lives in a task of
that group or of a group under it, so nothing outlives the run.

- `_stop_on_signal` turns SIGTERM and SIGHUP into the same path as ^C.
  `_stop_with_parent` does the same when the process that started the
  run exits. Both cancel one scope, `sequence`, and nothing else.
- `drive` in `vivarium/driver.py` holds a second task group. The tests
  call it without the command line:
  - `Session.follow` copies each guest's journal into the events, for
    the whole run, a pause included.
  - With a control socket, `Controller.serve` listens on `control.sock`
    and `remote.serve` on the socket that `vivarium.pytest_host` uses.
    Both sockets exist before the first guest boots.
  - With `--interactive`, `repl.serve` attaches a REPL.
- `drive` writes `run.json`, then enters `Session.live`, a third task
  group for the run's background tasks, such as a cloud instance's boot.
  `_sequence` runs inside it.

## A guest's journal

`vivarium-journal.service` in the guest runs `journalctl --follow` into
`/artifacts/journal.jsonl`, a file on the host. `Session.follow` reads it
while the run goes on, and `Session.drain` once more at its end.

journald tells a follower of new entries on a timer, 0.4 to 0.5 s late
(nixidae/nixidae#1613). So a guest that powered off lost its last lines.
Two things keep them:

- **The order.** The unit is ordered before `sysinit.target`, so systemd
  stops it after every service with default dependencies, a slow one too.
  On openSUSE cloud-init starts it later, and the order of the stop is the
  same. It starts after `systemd-journal-flush.service`: a follower that
  was up before journald moved its files to `/var` got no entry after the
  move (measured on NixOS).
- **The exit.** `--synchronize-on-exit` makes `journalctl` ask journald, at
  its SIGTERM, to write all that it was sent, and print up to there.
  openSUSE Leap and VyOS have a journald that refuses this request. There
  `ExecStop` runs `journalctl --sync` first, and a line in the
  milliseconds between the two can be lost.

`TimeoutStopSec` is 3 s for each step of the stop. A journald that never
answers costs one step, two with an `ExecStop`. A `journalctl` that nothing
can kill, because a write to the host hangs, costs 12 s, or 15 s. Both are
under `POWEROFF_GRACE`, 20 s, after which the host kills the guest. The
host waits for no line of the file at a poweroff.

These lines do not reach the host: what systemd, the kernel and a unit
without default dependencies log after the stream has stopped, and the
last half second of a guest that is killed.

`checks.last-words` holds this, on NixOS, openSUSE Leap and VyOS.

## The sequence

`_sequence` in `vivarium/driver.py` is the order of a run:

1. **Boot.** `Session.boot` prepares the run (`Session.prepare`) and
   boots the guests. A full run boots every guest first, because a phase
   may reach a peer that it names nowhere. Under `--only`, each phase
   boots its own guests when it starts (`Session.ensure`).
2. **Pause at start**, with `--break start` or `--interactive`.
3. **The phases**, in `_schedule` (below).
4. **Pause at the end**, with `--break end` or `--interactive`.
5. **Hold**, with `--hold`. When every phase passed, the run pauses at
   `ready`. A `continue` there runs what a `reload` added, then holds
   again. Only `ctl stop` ends the hold.

The `finally` block of `_sequence` runs in a shielded cancel scope, so a
^C or a signal still writes the evidence and stops the guests:

1. `Session.drain`: the guests' last journal lines.
2. `Session.write_output`: `status`, `phases.json` and `report.json`,
   then the `run_finished` event.
3. `Session.teardown`: each guest powers off. A run with no control
   socket kills them, because nobody can reach them any more, except a guest
   whose `vivarium.persist` store the next run gets.
4. `Session.write_report`: `report.json` again, with the time of the
   teardown.
5. `access.empty`: the run removes its access files, because a
   kubeconfig there names guests that are gone.

With a `timeout`, `drive` holds a `RunLimit` (`vivarium/limit.py`) for the
length of the sequence. `_stop_at_limit` waits for the clock and cancels
`sequence`, as `ctl stop` does. `Controller.pause` stops the clock, and the
`finally` block ends it before its first step, so a slow teardown is no
timeout. A phase that blocks the loop, or a sync test in pytest's thread,
holds the cancel back. So `RunLimit._watch`, a thread, waits `GRACE` seconds
more and calls `_end_process`: `Session.give_up` writes the verdict without
the loop, and the process exits. The guests die with it.

`run` then returns 0 when every phase passed or was deselected
(`phases.passed`), and 1 otherwise. A stopped run returns the status of
its stop.

## The phases

`_schedule` starts each phase as soon as it may start. It does not run
in waves: a wave waits for its slowest phase. Each time a phase ends, it
asks the pure functions in `vivarium/phases.py` again:

- `ready`: the pending phases whose every `after` has an answer. A
  failure marks its dependents `skipped` first, so a phase that is still
  pending after a failure is an `always` phase.
- `launchable`: the ready phases that hold no guest that a running phase
  holds. A phase holds the guests in its `nodes`, or every guest when it
  has none. A pytest phase always holds every guest, because
  `pytest.main` is not reentrant in one process.

`--serial` starts one phase at a time. A breakpoint or a failure under
`--break-on-failure` stops new phases, and the pause begins when the
running phases have ended. So a paused run has no phase running, and a
phase that a person runs by hand never races a scheduled one.

`Session.run` runs one phase. It boots the phase's guests
(`Session.ensure`), makes the phase's own `vms` (`Session.view`), and
calls the script's `test(vms)` or runs pytest. A phase's `vms` holds its
own guests and phase name, and the run's one `RunContext`: `settings`,
`artifacts`, `access`, `shared` and the other run values are properties
that read it. `Session.prepare` makes the context once; a reload
replaces it with the new `settings` and `knobs`. On a failure, it marks
the dependents `skipped` (`skipped_by`).

A phase changes state only by a move (`phases.Move`). The pure function
`phases.transition` holds the one table of moves (`MOVES`) and refuses a
move that the state does not allow. `Session._finish` applies a move and
emits `phase_finished`; it is the one place that emits that event.
`Session.run` starts a phase with the same function, so a second start
of a running phase raises `IllegalMove`.

`_schedule` keeps its own list of the phases that failed since its last
pause. That list is not a state: a phase that fails when a person runs
it by hand at a pause does not cause a second pause.

```{graphviz} phase-states.dot
```

| State | Meaning | The run passes |
| --- | --- | --- |
| `passed` | the phase ended with no error | yes |
| `unneeded` | the phase found its work done already (`vms.skip`) | yes |
| `deselected` | `--only` left the phase out | yes |
| `failed` | the phase raised an exception | no |
| `skipped` | a phase in its `after` failed | no |
| `interrupted` | the run stopped while the phase ran | no |
| `pending` | the phase never started | no |

An `always` phase is not skipped by a failure before it, and it stops
the skip from reaching the phases after it (`dependents`). When a failed
phase runs again by hand and passes, the phases it skipped are `pending`
again (`unskipped`).

## The control socket

`Controller` in `vivarium/control.py` serves `control.sock`, a Unix
socket with mode 0600 in the run's runtime directory
(`vivarium/places.py`). A request is one JSON line with an `Op`, and
the reply ends with one JSON line. A request that asks for a stream
(`exec`, `inject` and `pytest` from `vivarium ctl`) gets its output in
lines before the reply. `vivarium ctl`, `vivarium monitor` and the MCP
server are its clients.

- `state`, `exec`, `inject`, `stop`, `segment`, `switch`, `watch` and
  `env` work at any time (`Controller.ANY_TIME`). `exec` runs Python in
  the session's namespace, where `vms`, `session` and each guest are
  names. `env` answers the variables the phases exported, which
  `vivarium env` and `vivarium shell` set.
- `pytest`, `run`, `reload` and `continue` work only while the run is
  paused.
- `watch` streams the run's channel events (`vivarium/feed.py`) until
  the run ends. `vivarium monitor` reads it.
- `stop` cancels `sequence` after the reply, as a signal does. At
  `ready`, it ends the hold and the run exits with its verdict.

A pause is `Controller.pause`: it emits `paused` (or `ready`) and the
command lines that reach the run, then waits for `continue`.

`reload` and `switch` carry a store path that the `vivarium` CLI
evaluated and built. `Session.reload` takes the new phases, settings and
knobs, and refuses changed guests, templates or segments. `switch` adds a closure to
one guest (`Machine.add_closure`), switches it (`Machine.switch_to`) and
changes its forwards to the new `vivarium.inbound`
(`Machine.switch_inbound`).

A sandboxed check runs with `--no-control`: it has no control socket,
no remote socket and no pause.
