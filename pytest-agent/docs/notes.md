# Print a value from a test

`print()` in a test goes to that test's log, where you must go and look. A note
also comes back at the end of the run:

```python
def test_resolution(agent_notes):
    agent_notes.note(store=store_path, backend=backend)
    agent_notes.attach("payload.json", raw_response)
```

```text
[pytest-agent] notes:
[pytest-agent]   tests/test_store.py::test_resolution  store=/nix/store backend=daemon
```

`note` also works with no fixture, from any depth in the code under test:

```python
from pytest_agent import note


def resolve(digest):
    note(resolving=digest)
```

## Where a note goes

| Place | For |
| --- | --- |
| the end of the terminal output | reading it now |
| the test's `.log`, above the traceback | reading it with the failure |
| `index.jsonl`, in `notes` | selecting tests by it, with `jq` |
| `notes.jsonl`, one line for each call | a test that crashes the process: the line is written at once |

- A value can be of any type. One that is not JSON is its `repr`.
- When a test notes one name many times, the last value counts. `notes.jsonl` and
  the test's `.log` have all of them.
- A value over 2000 characters is cut, except in `notes.jsonl`. Use `attach` for
  it. Its file is in `<test>.files/`, and the end of the run names it.
- With agent mode off, a note is a `print`.

## In place of `python -c`

A small test costs the same to write as a `python -c`, and it has your fixtures,
your environment and your imports:

```python
def test_what_does_resolve_return(agent_notes, store):
    agent_notes.note(result=resolve(store, "0lqkw72fqnp7q1kr"))
```

Run the file, read the answer at the end, and delete the file.

## The functions

```{eval-rst}
.. autofunction:: pytest_agent.note

.. autofunction:: pytest_agent.attach

.. autofunction:: pytest_agent.attachment_dir
```
