# What the terminal shows

## Only what the next step needs

A run prints where its files are, a line of progress now and then, one path for
each failure, and the counts. The path is the test id in another form, so the id
is not printed twice.

The line of progress shows the counts and the present test. When both move, the
run moves. The interval grows from 10 to 60 seconds, so that a long run does not
fill the screen with it.

## Why notes are an exception

What can go to a file does not go to the terminal, except a
[note](notes.md). An agent that must open a file for a value needs one more
turn. A note answers in the run that it was added to. Nobody gets one
without asking for it, and `--agent-max-note-lines` keeps many of them from
hiding the failures.

## The reports of other plugins

The plugin sends pytest's own report to `terminal.txt`. Other plugins print
through the same writer, such as the table of `pytest-cov` or `--durations`. Their
part is taken out again, printed, and saved as `reports.txt`. The plugin finds it
by the order in which pytest calls its hooks, so a plugin that it does not know
works too.

A report over `--agent-max-summary-lines` is not printed in part. Half a table of
coverage looks like a whole one: an agent once read the first and last rows, and
decided that most of the code had no tests. You get the first line and the path.
The total coverage gets a line of its own.

## Never the reason that a run fails

The plugin watches a run. A fault in the plugin must not stop it.

- When it cannot write its directory, agent mode turns itself off, says so on
  stderr, and pytest runs as usual.
- When it cannot write the log of one test, the outcome is still recorded, with
  the reason in `capture_error`.

It always says so. If it did not, `last-failures` would answer with an old run,
and nobody would know.
