# pytest-agent

A pytest plugin for test runs that a coding agent drives. The terminal shows a
few lines. Everything else, for each test, goes to files that you query after the
run.

**Documentation: <https://nixidae.org/pytest-agent/>**

```sh
pip install git+https://github.com/nixidae/pytest-agent
```

```console
$ pytest --agent
[pytest-agent] done in 0.0s -- 1 passed, 2 failed, 0 error, 0 skipped, 0 collection errors
[pytest-agent] 2 failed/errored:
[pytest-agent]   '.pytest-agent/runs-0001/test_cart.py/test_total_with_plums[cart0].log'
[pytest-agent]   '.pytest-agent/runs-0001/test_cart.py/test_total_with_plums[cart1].log'

$ pytest-agent digest
[1] 2x  KeyError: 'plum'
```

It turns itself on when a coding agent runs pytest. [SKILL.md](SKILL.md) tells the
agent how to use it.

Work happens in [nixidae/nixidae](https://github.com/nixidae/nixidae), and issues
go there.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
