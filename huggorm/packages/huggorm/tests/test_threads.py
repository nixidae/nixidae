"""Which threads huggorm starts, and when.

In a fresh interpreter each time, because this process already holds
an evaluator and so already runs the collector's markers.
"""

import subprocess
import sys

import pytest
from nixversion import needs_collector

PROBE = """
import os

def threads():
    return len(os.listdir("/proc/self/task"))

import huggorm_bindings as h
print(threads())
store = h.Store("dummy://")
print(threads())
state = h.EvalState(store)
print(threads())
"""

#: The probes count `/proc/self/task`, and the reason they exist, `unshare`, is Linux's too.
LINUX = pytest.mark.skipif(sys.platform != "linux", reason="counts threads in /proc/self/task")


@LINUX
@needs_collector
def test_nothing_runs_until_there_is_an_evaluator() -> None:
    """Import and a store start no thread; the evaluator starts the
    collector's markers.

    `unshare(CLONE_NEWUSER)` refuses a process with more than one
    thread, so a caller that imports huggorm before it enters a
    namespace needs the import to start none."""
    out = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, check=True)
    imported, opened, evaluating = map(int, out.stdout.split())
    assert (imported, opened) == (1, 1)
    assert evaluating > 1


START = """
import os
import huggorm_bindings as h
h.start_collector()
print(len(os.listdir("/proc/self/task")))
"""


@LINUX
@needs_collector
def test_a_caller_can_start_the_collector_before_an_evaluator() -> None:
    """For a caller that reads `nix-path` first: `start_collector` is
    where Nix copies `NIX_PATH` into it."""
    out = subprocess.run([sys.executable, "-c", START], capture_output=True, text=True, check=True)
    assert int(out.stdout) > 1


def test_the_collector_s_owner_is_the_importing_thread() -> None:
    """The thread Boehm treats as its main thread, and it must outlive
    every other. pytest imported huggorm on its main thread."""
    import threading

    from huggorm_bindings import collector_owner_thread

    assert collector_owner_thread() == threading.main_thread().native_id


@needs_collector
def test_a_dropped_root_returns_to_its_slab() -> None:
    """A root is a cell in an uncollectable slab of 4096, and a dropped
    one returns to a free list, on every lane: Determinate Nix's own
    slabs, and nix-thread-local-root-cells on the others
    (nixidae/nixidae#1557). So the slab stays, and holding as many again
    takes nothing new."""
    import gc

    from huggorm_bindings import EvalState, Store, collect_garbage, gc_stats

    state = EvalState(Store("dummy://"))
    held = [state.eval_expr(str(i)) for i in range(500)]
    collect_garbage()
    holding = gc_stats()["non_gc_bytes"]
    del held
    gc.collect()
    collect_garbage()
    assert gc_stats()["non_gc_bytes"] == holding
    _held_again = [state.eval_expr(str(i)) for i in range(500)]
    collect_garbage()
    assert gc_stats()["non_gc_bytes"] == holding


FORCE_ELSEWHERE = """
import threading
import huggorm_bindings as h
state = h.EvalState(h.Store("dummy://"))
x = state.eval_expr("{ x = builtins.foldl' (a: b: a + b) 0 (builtins.genList (i: i) 4000000); }", "/").get("x")
t = threading.Thread(target=lambda: state.force(x))
t.start()
t.join()
print(x.print_value())
"""


@needs_collector
def test_a_force_from_another_thread_registers_it_with_the_collector() -> None:
    """A force that collects before anything allocated on its thread
    aborted the process: Boehm's "Collecting from unknown thread"."""
    out = subprocess.run([sys.executable, "-c", FORCE_ELSEWHERE], capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "7999998000000"
