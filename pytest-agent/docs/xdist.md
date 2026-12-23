# With pytest-xdist

`pytest -n 8` works. There is one run directory, one line in `history.jsonl`, and
each command answers for the whole run.

Only the first process, the controller, writes. xdist sends it the report of each
test, with the traceback, the output and the times. A worker that wrote too would
make a run directory of its own, and each query would see one part of the run.

Three things are different. The first lines of the run name the first two:

- **Notes** go to the log of the test only. The worker has nowhere else to write
  them, so they are not in `notes.jsonl`, in `index.jsonl` or on the terminal.
- **There are no stacks of stuck tests.** The controller could only write its own
  stack, and would name a test that is not the cause. `watch` reports no `STUCK`
  either.
- **The present test** in the line of progress is one of several.

Run the test without `-n` when you need one of these.
