# Run a test from an agent

`packages.vivarium` holds what an agent uses: the `vivarium` CLI, the MCP
server `vivarium-mcp`, and a skill at `share/skills/vivarium/vivarium`. Link
the skill into the agent's skills directory. A Claude Code mod at
`share/claude-plugins/vivarium-runs` shows each run in a pane.

## With the MCP server

| Tool | What it does |
| --- | --- |
| `start`, `attach`, `stop` | Start a run in the background, take up one that another program started, end one. |
| `runs`, `state`, `events` | List the runs, a run's phases, its events by kind, guest, unit or phase. |
| `exec`, `inject`, `run_pytest`, `run_phase` | Run Python, a file, pytest tests or a declared phase against the live guests. |
| `reload`, `switch` | Give a paused run its edited phases, or one guest another module. |
| `segment` | Cut, restore or capture a segment. |
| `screenshot`, `tap`, `swipe`, `click` | See a QEMU guest's screen, and act on it with coordinates in that picture. |
| `resume` | Go on from a pause. |

`start` pauses the run at the first failure, and returns two monitor commands:

- `monitor`: pauses, failures and the verdict; exits 4 at a pause, 5 for a stopped run
  and 8 for one that ran past [its limit](run-a-test.md#limit-the-whole-run)
  ([all statuses](../run-output.md#exit-statuses)).
  Run it bare: a pipe or a `; echo` after it hides that exit status, and a
  pause then reads as success.
- `monitor_all`: every event, through pauses to the verdict.

Every tool takes a run's id or its `--out`. A run that another program
started, such as `vivarium up`, the pytest plugin or a shell, is attached
at first use, and `attach(out)` does the same explicitly. From then on its
new events arrive on the channel. The server never stops an attached run.
`runs` lists the runs the server reached and every other run up on this
host. `state` of a run that ended reads its `phases.json`.

## With shell commands

An agent that only runs shell commands does not need MCP. With the
`vivarium` CLI, one command starts the run and waits:

```console
$ vivarium run checks.breakpoint --out ./out --break-on-failure --until-pause
$ vivarium ctl --out ./out continue --wait
```

`--until-pause` starts the run in its own session, with its output in
`<out>/run.log`, and exits at the first pause or at the verdict: 4 at a
pause, then 0, 1, 2 or 5 as the monitor exits. The run and its guests
stay up after a pause. `continue --wait` does the same from a pause.

With a `nix run` driver instead:

1. Start the run in the background, with its output in a file.
2. Start `vivarium monitor <out> --quiet` in the background at the same
   time. It waits for the run, and exits at a pause or at the verdict.
3. Read `<out>/run.json` for the commands: the run writes it before the
   first guest boots. Do not scrape the output file for them.
4. At a pause, copy the `exec` line from the file, change the Python,
   and run it.
5. Run the `continue` line with `--wait`. It exits at the next pause or
   at the verdict, so there is no monitor to start again.
