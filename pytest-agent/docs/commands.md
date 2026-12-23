# The pytest-agent command

`pytest-agent` reads what a run wrote. A first argument that is none of the
commands below goes to pytest: `pytest-agent -x tests/` is
`pytest --agent -x tests/`.

`python -m pytest_agent` is the same program.

```{argparse} pytest_agent._query:build_parser
:prog: pytest-agent
```

```{argparse} pytest_agent.cli:build_rerun_parser
:prog: pytest-agent rerun
```
