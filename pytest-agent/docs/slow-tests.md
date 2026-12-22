# Slow, stuck and killed runs

## Profile a test

Add the fixture `profile` to a test. The test body stays as it is:

```python
def test_something_slow(profile):
    do_the_slow_thing()
```

[pyinstrument](https://github.com/joerick/pyinstrument) writes its report to
`test_something_slow.profile.txt`, next to the log of the test.

## A test that does not end

After `--agent-stuck-after` seconds on one test, the plugin writes the stack of
each thread to `<test>.stuck.txt`, and prints the path:

```text
[pytest-agent] still running after 300s: tests/test_store.py::test_gc -- stack dumped to .pytest-agent/runs-0259/tests/test_store.py/test_gc.stuck.txt
```

It does so five times at most. Stacks that are the same each time are a test that
hangs. Stacks that move are a slow test.

pytest has an option of its own for this, `faulthandler_timeout`. It also works
when a C function never gives control back to Python, and the plugin cannot do
that. pytest writes to stderr, once for each test. You can use both.

## A run that something kills

`timeout 500 pytest` sends SIGTERM. The plugin turns that into the interrupt that
pytest handles, so the run still ends with its result, and names the test:

```text
[pytest-agent] done in 500.2s -- 284 passed, 1 failed, 0 error, 3 skipped, 0 collection errors
[pytest-agent] interrupted by SIGTERM while running: tests/test_store.py::test_gc
[pytest-agent]   its stack, dumped while it ran: .pytest-agent/runs-0259/tests/test_store.py/test_gc.stuck.txt
```

`summary.json` has `killed_by` and `interrupted_at`. A second SIGTERM always ends
the process. A suite that handles SIGTERM itself keeps its handler.
