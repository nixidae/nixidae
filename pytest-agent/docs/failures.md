# Find what broke

Each run stays on disk with a number, so these commands never run a test again,
except `rerun`. They read the newest run, or the one that `--run` names.

| To know | Run |
| --- | --- |
| how many causes there are | `pytest-agent digest` |
| which tests failed, and where each log is | `pytest-agent last-failures` |
| everything about one test | `pytest-agent show NAME` |
| whether a test failed before your change | `pytest-agent history NAME` |
| what your change broke and fixed | `pytest-agent compare` |
| whether the failures are gone | `pytest-agent rerun` |

`NAME` is a test id, or a part of one that fits a single test.

## Start with the causes

`digest` groups the failures by exception. It ignores the parts of a message that
differ for each test, such as numbers, addresses, temporary directories and Nix
store hashes. Eighteen failures with one cause are one entry. The entry shows a
real message, and the lines of the traceback that are in your own code.

## Is this failure mine?

```console
$ pytest-agent history cart0
2 runs on disk (runs-0001..runs-0002); older runs are pruned, so this is not the full history

test_cart.py::test_total_with_plums[cart0] -- failed in 1 of the 2 runs
  runs-0002  passed      0.00s
  runs-0001  failed      0.00s
      KeyError: 'plum'
```

```console
$ pytest-agent compare
runs-0001 -> runs-0002: 0 newly failing, 2 newly passing, 0 still failing (2 tests in both runs)
newly passing:
  test_cart.py::test_total_with_plums[cart0]
    KeyError: 'plum'
  test_cart.py::test_total_with_plums[cart1]
    KeyError: 'plum'
only in runs-0001: 1 tests (`pytest-agent last-failures --run 1`)
```

`compare` takes the two newest runs, or the two that you name, in either order.
Both commands read only the runs that are on disk. `--agent-keep-runs` sets how
many stay.

## Run the failures again

`pytest-agent rerun` starts pytest with the tests that failed. It gives other
arguments to pytest, so `pytest-agent rerun -x` works. The new run is a run like
any other: `compare` shows what your fix changed.

pytest's own `--lf` remembers one run only. The first run with `-k` or `-x`
replaces the list that you work through. `rerun --run 12` takes the failures of
run 12, as long as it is on disk. After a run with no failures, `rerun` runs
nothing.

## Read the files

The files are made for `jq` too. The time that one test took, in each run:

```sh
jq -c 'select(.nodeid == "test_cart.py::test_total") | .duration_s' .pytest-agent/runs-*/index.jsonl
```

[](files.md) lists them.
