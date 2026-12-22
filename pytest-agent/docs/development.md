# Development

Work happens in [nixidae/nixidae](https://github.com/nixidae/nixidae), in
`pytest-agent/`:

```sh
nix-shell --run pytest
nix build --file . checks.pytest checks.lint checks.lint-strict checks.format checks.types
```

## How the tests work

Most of the plugin exists only inside a pytest run. So the tests start pytest
runs, in temporary projects, and read what those wrote:

- `pytest.Pytester` starts a run in the same process, and `run_cli()` starts the
  program as a process of its own.
- `tests/test_agent_workflow.py` is the whole path: a suite that fails, and each
  command that an agent then uses.
- `tests/test_interrupt.py` and a test in `tests/test_notes.py` kill a real pytest
  process.

A fixture removes each variable of an agent, and each `PYTEST_AGENT_*` variable,
before a test. Otherwise the inner runs would turn agent mode on by themselves,
and tests would pass for the wrong reason.

The suite has a directory for temporary files of its own. Two suites that share
pytest's directory clean up each other's files.

## The skill

`SKILL.md` is this site for an agent: what to run, in which order. When a command,
an option or a printed line changes, change it too.
