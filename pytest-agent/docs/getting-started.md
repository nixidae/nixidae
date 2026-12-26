# Getting started

## Install it

With pip, in the environment that runs your tests:

```sh
pip install git+https://github.com/nixidae/pytest-agent
```

With Nix, as an environment that has pytest, the plugin and what your tests
import:

```{literalinclude} getting-started/env.nix
:language: nix
:caption: env.nix
```

```sh
nix build --file env.nix
./result/bin/pytest
```

pytest finds an installed plugin by itself. There is nothing to add to your
`conftest.py`.

## Run some tests

```{literalinclude} getting-started/test_cart.py
:language: python
:caption: test_cart.py
```

```console
$ pytest --agent
[pytest-agent] run 1, pid 3411737: writing full per-test detail to: /home/me/cart/.pytest-agent/runs-0001
[pytest-agent] done in 0.0s -- 1 passed, 2 failed, 0 error, 0 skipped, 0 collection errors
[pytest-agent] 2 failed/errored:
[pytest-agent]   '.pytest-agent/runs-0001/test_cart.py/test_total_with_plums[cart0].log'
[pytest-agent]   '.pytest-agent/runs-0001/test_cart.py/test_total_with_plums[cart1].log'
[pytest-agent] shared root cause? pytest-agent digest
[pytest-agent] full detail: /home/me/cart/.pytest-agent/runs-0001 (see index.jsonl)
```

A coding agent does not need `--agent`: the plugin
[turns itself on](agents.md) when an agent runs pytest.

Add `.pytest-agent/` to your `.gitignore`.

## Ask what broke

```console
$ pytest-agent digest
runs-0001 (.pytest-agent/runs-0001): 2 failed/errored of 3 recorded, 1 distinct root cause

[1] 2x  KeyError: 'plum'
     first-party frames, outermost first:
       test_cart.py:18
       test_cart.py:9
       test_cart.py:9
     - test_cart.py::test_total_with_plums[cart0]
     - test_cart.py::test_total_with_plums[cart1]

full detail for any one of these: pytest-agent show '<nodeid or substring>'
```

Two failures, one cause: `plum` has no price. `pytest-agent show cart0` prints
the whole log of one test, with its traceback and its output.

## Fix it, and run only what failed

Add `"plum": 4` to `PRICES`.

```console
$ pytest-agent rerun
re-running 2 failed from .pytest-agent/runs-0001
[pytest-agent] run 2, pid 3411985: writing full per-test detail to: /home/me/cart/.pytest-agent/runs-0002
[pytest-agent] done in 0.0s -- 2 passed, 0 failed, 0 error, 0 skipped, 0 collection errors
[pytest-agent] full detail: /home/me/cart/.pytest-agent/runs-0002 (see index.jsonl)
```

Next: [find what broke](failures.md) in a larger suite, or
[follow a run in the background](background-runs.md).
