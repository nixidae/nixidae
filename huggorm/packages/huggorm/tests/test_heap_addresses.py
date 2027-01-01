"""No plain number keeps an evaluation in the collector's heap.

The collector takes a word that equals an address in the heap for a
pointer, and keeps the object there with all that it reaches.
``test_collection_residue`` failed in 1 to 3 of 100 runs on two kinds of
plain number (nixidae/nixidae#2512), and each has a patch and a test here:

- a word of two 32-bit halves, a small number below and half of an old
  pointer above, is an address just above a 4 GiB line
  (bdwgc-heap-avoids-half-words.patch);
- the end of a mapping is the first address of heap that the kernel maps
  right above. The collector had two: the end of a thread's stack, in its
  record of the thread, and the end of its own latest mapping, which needs
  a heap that grows down and has no test here (bdwgc-hide-stack-end.patch).

In a child: both look at the whole process.
"""

import subprocess
import sys

import pytest
from nixversion import needs_collector

LIBGC = """
import ctypes
import pathlib
import threading
import huggorm_bindings

names = [line.split()[-1] for line in pathlib.Path("/proc/self/maps").read_text().splitlines()]
gc = ctypes.CDLL(next(name for name in names if "/libgc." in name or "/libgc-" in name))

class StackBase(ctypes.Structure):
    _fields_ = [("mem_base", ctypes.c_void_p), ("reg_base", ctypes.c_void_p)]

def register():
    base = StackBase()
    assert gc.GC_get_stack_base(ctypes.byref(base)) == 0
    assert gc.GC_register_my_thread(ctypes.byref(base)) == 0
    return base.mem_base
"""

# 6 GiB of address space: more than fits between two lines.
# Objects that hold no pointer: nothing writes to them.
HEAP = (
    LIBGC
    + """
gc.GC_malloc_atomic_ignore_off_page.restype = ctypes.c_void_p
gc.GC_malloc_atomic_ignore_off_page.argtypes = [ctypes.c_size_t]
MIB = 1 << 20
SIZE = 16 * MIB
gc.GC_disable()
objects = [gc.GC_malloc_atomic_ignore_off_page(SIZE) for _ in range(384)]
assert all(objects)
# MiB of an object's first and last byte above the line under them.
print(*[at % (1 << 32) // MIB for start in objects for at in (start, start + SIZE - 1)])
"""
)

# Every object that a collection marked and that it scans, word by word.
RECORD = (
    LIBGC
    + """
ends = []
ready, leave = threading.Event(), threading.Event()

def registered():
    ends.append(register())
    # Its own collection: one of another thread would suspend it, and write its record.
    gc.GC_gcollect()
    ready.set()
    leave.wait()
    gc.GC_unregister_my_thread()

gc.GC_allow_register_threads()
thread = threading.Thread(target=registered)
thread.start()
ready.wait()
found = []
Visit = ctypes.PYFUNCTYPE(None, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p)
inner = ctypes.PyDLL(gc._name)
inner.GC_get_kind_and_size.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
# The world runs, and nobody allocates: the other thread waits.
inner.GC_enumerate_reachable_objects_inner(Visit(lambda at, size, _: found.append((at, size))), None)
POINTER_FREE = 0
held = [
    at
    for at, size in found
    if inner.GC_get_kind_and_size(at, None) != POINTER_FREE and ends[0] in (ctypes.c_size_t * (size // 8)).from_address(at)
]
leave.set()
thread.join()
print(len(found), len(held))
"""
)


def run(child: str) -> list[int]:
    done = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return [int(word) for word in done.stdout.split()]


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
@needs_collector
def test_the_heap_has_no_address_just_above_a_4_gib_line() -> None:
    above = set(run(HEAP))
    assert min(above) >= 64, f"MiB above a line that belong to the heap: {sorted(above)[:8]}"


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
@needs_collector
def test_no_scanned_object_holds_the_end_of_a_stack() -> None:
    marked, held = run(RECORD)
    assert marked, "the walk saw no object"
    assert held == 0
