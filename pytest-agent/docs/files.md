# The files of a run

Each run has a directory of its own under `.pytest-agent/`, next to the
configuration of pytest. No run writes over another one.

```text
.pytest-agent/
  history.jsonl                one line for each run that ended
  runs-0001/
    meta.json                  what the run is
    status.json                where the run is now
    summary.json               what the run did
    index.jsonl                one line for each test
    notes.jsonl                one line for each note
    terminal.txt               what pytest alone prints
    reports.txt                what other plugins print at the end
    collect_errors/            one log for each file that did not import
    tests/test_foo.py/
      test_bar.log             the traceback, the output and the logging
      test_bar.json            the line of index.jsonl
      test_bar.files/          what the test attached
      test_bar.profile.txt     the report of the profile fixture
      test_bar.stuck.txt       the stacks of a test that ran too long
```

A file that has nothing to say is not there.

## Which file to read

`meta.json`
: The number, the name, the start, the process id and the arguments. It is there
  before the first test runs.

`status.json`
: The test that runs now, and the counts so far. The run writes it again every
  `--agent-status-interval` seconds, and `watch` reads it.

`summary.json`
: The counts, the time, the exit status, the git revision, and what killed the
  run. It is there when the run ends. `history.jsonl` has the same line for each
  run, and it is never cleaned up.

`index.jsonl`
: For each test its id, its outcome, its time, its log and its notes. A failure
  also has `crash`, with the exception and its place, and `frames`, with
  `first_party` true for your own code. `capture_error` says why a log could not
  be written.

`terminal.txt`
: The file to read when the problem is in pytest, not in a test.

## The path of a test

The path is the test id with `/` for `::`. A `/` in a parameter becomes `_`, and
a very long name is cut. Such a name ends in `~` and a short hash, and the list of
failures prints the id after the path.

## The newest run

The first and the last line of a run name its directory. The last line of
`history.jsonl` does too:

```sh
tail -n1 .pytest-agent/history.jsonl | jq -r .run_dir
```

## Clean up

After each run, the plugin deletes the oldest directories over
`--agent-keep-runs`. Runs with a name have a second limit of the same size. A run
that still goes stays.
