"""A released root keeps nothing alive.

`nix-thread-local-root-cells.patch` puts each root's `shared_ptr`
control block in a 32-byte cell of an uncollectable slab. Freeing a cell
wrote its free-list link over the block's first word, the vtable
pointer, and left the `Value *` further in. The collector scans every
slab, so the stale pointer kept the released value and everything it
reaches. `pynix search` kept about 20 MiB per index build this way
(nixidae/nixidae#533).

In a child: the measure is process-wide.
"""

import pathlib
import subprocess
import sys

import pytest
from nixversion import needs_collector

from huggorm_dsl.declare import NIX_2_35

# One round's graph is 29 MiB. On Nix 2.34 the collector keeps the last one, in
# most runs, and never a second: accepted for that release (nixidae/nixidae#1955).
LIMIT_MIB = 8 if NIX_2_35 else 40

CHILD = """
import gc
import sys
import anyio
from huggorm import AsyncSession
from huggorm_bindings import collect_garbage, gc_stats

# An attribute set over a large forced graph: only the value Python holds reaches it.
EXPR = '''
let l = builtins.genList (i: { n = i; s = "x${toString i}"; }) 200000;
in builtins.deepSeq l { inherit l; }
'''

async def main():
    for _ in range(6):
        async with AsyncSession(sys.argv[1]) as session:
            state = session.eval(session.store())
            value = await state.eval_expr(EXPR, "/")
            await value.type_name()
            # Released inside the session, while the state is alive.
            del value
        gc.collect()
        await anyio.to_thread.run_sync(collect_garbage)
        print(gc_stats()["used_bytes"] >> 20, flush=True)

anyio.run(main)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="measured on Linux only")
@needs_collector
def test_a_released_root_keeps_nothing(tmp_path: pathlib.Path) -> None:
    done = subprocess.run(
        [sys.executable, "-c", CHILD, str(tmp_path / "store")], capture_output=True, text=True, timeout=300
    )
    assert done.returncode == 0, done.stderr[-2000:]
    used = [int(line) for line in done.stdout.split()]
    assert len(used) == 6, done.stdout
    assert max(used) < LIMIT_MIB, f"MiB in use after each round: {used}"
