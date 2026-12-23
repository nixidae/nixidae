# pytest-agent

A pytest plugin for test runs that a coding agent drives. The terminal shows a
few lines. Everything else, for each test, goes to files that you query after the
run.

An agent that reads a long test log pays for every line, and it cuts the log
short to save them. The lines that it cuts are often the ones that explain the
failure. pytest-agent prints one path for each failure, and keeps the rest:

```console
$ pytest
[pytest-agent] done in 0.0s -- 1 passed, 2 failed, 0 error, 0 skipped, 0 collection errors
[pytest-agent] 2 failed/errored:
[pytest-agent]   '.pytest-agent/runs-0001/test_cart.py/test_total_with_plums[cart0].log'
[pytest-agent]   '.pytest-agent/runs-0001/test_cart.py/test_total_with_plums[cart1].log'
[pytest-agent] shared root cause? pytest-agent digest
```

It needs Python 3.11 or later. It does not need Nix, and it works for a person
too: `pytest --agent` turns it on by hand.

```{toctree}
:maxdepth: 1
:caption: Start

getting-started
agents
```

```{toctree}
:maxdepth: 1
:caption: Guides

failures
background-runs
notes
slow-tests
```

```{toctree}
:maxdepth: 1
:caption: Reference

options
commands
files
```

```{toctree}
:maxdepth: 1
:caption: Explanation

terminal
pipe-guard
archive
xdist
```

```{toctree}
:maxdepth: 1
:caption: Contributing

development
```
