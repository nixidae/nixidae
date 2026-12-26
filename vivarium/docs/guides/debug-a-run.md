# Debug a run

Do not edit a phase and start a new run to try the edit. Pause the run,
look inside, and send the edited file to the guests that are already up:

```{recording} ../recordings/debug.cast
:poster: 53

The check asks for port 80 and fails, and the run waits with the guest still up. `exec`
shows that nginx listens on port 8080. The corrected check passes against the same guest.
```

## Pause a run

```console
$ nix run --file . mine.driverDebug -- --out ./out      # pause on the first failure
$ nix run --file . mine.driver -- --out ./out --break check   # pause before `check`
$ nix run --file . mine.driver -- --out ./out --break end     # pause after the last phase
$ nix run --file . mine.driverInteractive -- --out ./out  # a REPL, paused before anything runs
```

`--break` takes a phase name, or one of three points: `start` (before the
first phase), `failure` (when a phase fails) and `end` (after the last
phase). A phase with one of those names is an error, because `--break`
could not tell the two apart.

A paused run keeps its guests up with the state the failure left, and the
evidence is written first. At each pause the run prints the commands that
reach it, with absolute paths.

## Look inside a paused run

A paused run keeps its guests up, in the state the failure left.

```console
$ vivarium ctl --out ./out state
$ vivarium ctl --out ./out exec 'print((await one.succeed("systemctl --failed")).stdout)'
$ vivarium ctl --out ./out exec - < snippet.py
```

`exec` runs Python with top-level `await`. `vms` holds every guest, and
each guest is also a name of its own. A name you set stays for the next
`exec`. `exec` and `inject` also work while phases run.

## Fix a failing test without a new run

Change the test file and send it to the guests:

```console
$ vivarium ctl --out ./out inject ./tests/check.py         # a file's `async def test(vms)`
$ vivarium ctl --out ./out pytest ./tests/guest -- -k etcd # pytest tests
$ vivarium ctl --out ./out run check                       # a phase from the test
```

`inject` and `pytest` read the file each time, so edit and send again.
A helper module the file imports stays the copy the run imported. To
read an edited helper again, name its directory: `--reload ./lib`.

To change the phases themselves, edit the test's Nix or its scripts and
reload a run you started by attribute:

```console
$ vivarium reload --out ./out             # evaluate again; the run takes the new phases
$ vivarium ctl --out ./out run check      # the new `check`, against the same guests
```

`reload` evaluates the session again and builds it, with the phases'
type check. The paused run then takes the new phase list: scripts,
pytest specs, `after`, `nodes`, settings and knobs. A phase that ran
keeps its verdict until it runs again, and a new phase runs when the
run resumes. The run refuses the reload when a guest, a template or a
segment changed: a guest needs a new run, or [`switch`](#change-a-running-guests-configuration).
The run must be paused. Like `switch`, `reload` reads the attribute from `<out>/run.json`, and the
MCP server has a `reload(run)` tool.

When the test passes, resume:

```console
$ vivarium ctl --out ./out continue
```

`continue` returns when the run is no longer paused. With `--wait`, it
returns at the next pause or at the verdict instead, and exits as
`vivarium monitor` does ([exit statuses](../run-output.md#exit-statuses)).

`vivarium ctl --out ./out watch` prints the run's progress, pauses,
failures and verdict, one line each, until the run ends. Every run with
a control socket serves this stream; `vivarium monitor` reads it too.

`state` says why the run paused and, for each failed phase, the first
line of its error. `vivarium ctl --out ./out --json state` gives the
whole reply as JSON, with each error in full.

To end a run without the phases that are left, stop it:

```console
$ vivarium ctl --out ./out stop
```

`stop` works paused or running. It returns when the run has exited, after
the guests are down. The run exits 5, and its verdict says `stopped`, not
`failed`.

## Change a running guest's configuration

Write the change as a module file and apply it to a run you started by
attribute:

```console
$ vivarium run checks.switch --out ./out --break switch &
$ vivarium switch --out ./out --node one --module ./more.nix
$ vivarium switch --out ./out --node one --module ./more.nix --action test
```

`switch` reads the attribute and the file from `<out>/run.json`. A run
started this way prints its own `switch` line at each pause, and
`run.json` holds it. Copy it and change `--node` and `--module`. A run
started by `nix run` prints none: only the `vivarium` CLI can evaluate
it again. To evaluate such a run's session anyway, name the attribute:
`vivarium switch checks.switch --file . --out ./out ...`.

The MCP server's `switch` tool does the same: `switch(run, node, module)`.

The host evaluates the session again with the module on the node, and
builds the system. The guest gets the new closure in its store view and
its Nix database, then switches. Edit the file and apply it again to
iterate. Each apply is the booted configuration plus the file, so a
unit you remove from the file is stopped.

The evaluation reads the working tree as it is now. An edit to the
session's own files reaches the guest too.
