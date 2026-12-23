# Follow a run in the background

## Give the run a name

A long suite runs while you do other runs, so its number is hard to know. A name
is not:

```sh
pytest --agent-label full tests/ &
pytest tests/test_parser.py
pytest-agent last-failures --run full
pytest-agent rerun --run full
```

- The name works while the run goes. The answer then says on stderr that it is
  not complete.
- Runs with a name have their own limit of `--agent-keep-runs`. Short runs in
  between do not push the long one out.
- Two runs may have one name. The newest one answers.
- A name cannot be digits only, because `--run 42` means run 42.

## Wait for events, not for the end

`watch` prints one line when something happens, and ends when the run ends:

```console
$ pytest-agent watch --run full
pytest-agent: watching .pytest-agent/runs-0042
FAIL  tests/test_parser.py::test_roundtrip -- AssertionError: 3 != 4
STUCK 124s tests/test_net.py::test_timeout -- stack: .pytest-agent/runs-0042/tests/test_net.py/test_timeout.stuck.txt
DONE  runs-0042 [full]: 4 failed, 835 passed, 10 skipped in 214s (exit 1) -- pytest-agent digest --run full
```

| Line | Means | Exit status |
| --- | --- | --- |
| `FAIL`, `ERROR` | a test failed, or a file did not import | |
| `STUCK` | a test has run for `--stuck-after` seconds; again at each doubling | |
| `DONE` | the run ended | `0`, or `2` after a failure or an interrupt |
| `DIED` | the process is gone and wrote no result: a crash, or a kill for memory | `3` |

Exit status `1` means that there was nothing to watch.

Because of `DIED`, no output means that the run is healthy.

You can start `watch` before the run. It waits `--wait` seconds for the run to
appear. With no `--run` it follows the newest run that still goes. After ten
failures it only counts them, and `DONE` has the total.

## From an agent

One line for each event, and an end, is what an agent's monitor needs. In Claude
Code, start the suite as a background command and `watch` as a monitor:

```text
Bash(run_in_background=true):  pytest --agent-label full tests/
Monitor(command="pytest-agent watch --run full --wait 120", timeout_ms=3600000)
```

Give the monitor a longer timeout than the suite takes.
