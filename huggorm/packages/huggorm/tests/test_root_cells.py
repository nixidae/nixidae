"""A thread's root cells when Python drops the thread (nixidae/nixidae#1772).

`nix/patches/nix-thread-local-root-cells.patch` keeps each thread's free
root cells in a `thread_local`, and its TLS destructor gives them back.
An evaluation thread has a 60 MiB stack (`EVAL_STACK`), more than
glibc's 40 MiB stack cache (`__nptl_stack_cache_maxsize`), so glibc
frees such a thread's TLS as soon as its stack is released. When Python
drops a thread it never joined, `pthread_detach` releases the stack on
the dropping thread, after the thread exited.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

_DROPPED = """
import gc, os, sys, threading, time
from huggorm_bindings import EvalState, Store, gc_release_thread

def work():
    state = EvalState(Store("dummy://"))
    values = [state.eval_expr(f"{{ a = {i}; }}") for i in range(300)]
    del values, state
    gc_release_thread()

threading.stack_size(60 * 1024 * 1024)
thread = threading.Thread(target=work)
thread.start()
threading.stack_size(0)
# `is_alive` turns false before the C thread runs its TLS destructors.
while os.path.exists(f"/proc/self/task/{thread.native_id}"):
    time.sleep(0.01)
if sys.argv[1] == "join":
    thread.join()
del thread
gc.collect()
print("done")
"""


@pytest.mark.skipif(os.environ.get("HUGGORM_SANITIZER") != "thread", reason="not a TSAN lane")
@pytest.mark.parametrize("end", ["join", "drop"])
def test_an_evaluation_thread_that_rooted_values_ends_without_a_report(end: str) -> None:
    """In a fresh interpreter, so a report fails this test and no other.
    300 roots overflow the thread's 128 cached cells, so it spills while
    it runs and gives cells back at its exit."""
    done = subprocess.run([sys.executable, "-c", _DROPPED, end], capture_output=True, text=True, check=False)
    assert "ThreadSanitizer" not in done.stderr, done.stderr
    assert done.returncode == 0 and done.stdout.strip() == "done", done.stderr
