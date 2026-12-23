# How the runs stay on disk

## Many runs at once

Two runs can write to one `.pytest-agent/` at the same time. Nothing in it needs
an agreement between them:

- There is no link to the newest run. Two runs that end together would fight over
  it. The last line of `history.jsonl` answers the same question.
- `history.jsonl` has no lock. A run adds its line in one append, and Linux does
  not mix two appends to a local file. Four processes that added lines of up to
  709 KB together made no broken line. On a network file system this does not
  hold.
- A run that still goes has a `.lock` file, so that the clean-up of another run
  leaves it alone.
- There is no index of the names. `--run full` reads the `meta.json` of each run.
  There are few of them, and `meta.json` is there from the start, so the name also
  finds a run that was killed.

## Is the run alive?

`watch` takes the process id from `meta.json` and asks the kernel. The age of
`status.json` is not enough, because a killed process leaves each file as it was.

In another container, or on another machine, the process id means nothing. `watch`
can then wait for a run that is gone. It does not report the end of one that
lives.

## Why not pytest's own directories

pytest numbers and cleans up its temporary directories too. The plugin does not
use them:

- pytest deletes the directory of `--basetemp` at each start. That would delete
  all earlier runs.
- The functions behind it are not part of the public interface.
- They are temporary, and this is an archive. A project that keeps no temporary
  directories would lose its history as well.
