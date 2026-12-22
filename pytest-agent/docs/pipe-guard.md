# Why pytest refuses a pipe

```console
$ pytest | tail -20
pytest-agent: refusing to run -- stdout is piped directly into 'tail', which truncates pytest's output and can hide the real failure.
```

`tail`, `head` and `grep` remove output. When the cause is in the part that they
remove, an agent runs the suite again with another filter, or decides on what it
has. In agent mode the output is already short, so a filter can only take away
the line that matters. pytest ends with status 2 before it collects a test.

## What it refuses

`head`, `tail`, `cut`, `sed`, `awk` and each kind of grep, such as `rg`, `ag` and
`ugrep`. An agent that may not use `grep` tries `rg` next.

It allows:

- `tee`, which keeps everything.
- `wc`. Whoever asks for a count does not take it for the output.
- a run that only prints a list, such as `--collect-only` or `--help`. No test
  runs, so there is no failure to hide. `--setup-only` is not one of these: it
  runs fixtures, and they can fail.

The commands of `pytest-agent` are not guarded. Filter them as you like.

## How it finds the reader

It looks for the process that reads the other end of the pipe, in `/proc`. On a
system with no `/proc` it allows everything. It takes three names of that
process: `argv[0]`, the name of the command and the file of the program. One of
them is not enough. Claude Code replaces `grep` by a shell function that starts
its own program under the name `ugrep`, and there only `argv[0]` tells the truth.

It does not look at the other arguments, because `tee grep.log` is an honest
command. A guard that refuses honest commands is one that people turn off.

It looks at the first reader only, so `pytest | cat | grep x` passes. To follow
the chain it must know which programs keep the output: `tee out.log | tail` loses
nothing.

## Turning it off

`--agent-allow-pipe`, or `PYTEST_AGENT_ALLOW_PIPE=1`, turns the guard off. The
refusal does not mention it. An agent that reads the refusal must stop cutting the
output, and not learn a flag to go on.
