"""File trees an async program serves to Nix (nixidae/nixidae#740).

An object with the `AsyncSourceAccessor` methods stands in for a
`SourceAccessor`. Nix calls a stub on the worker thread, and the hook
runs on the loop, in the task that awaits the call.
"""

import json
import pathlib
import threading
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import pytest
from nixversion import PURE_EVAL
from test_source_accessor import SOURCE, Memory

from huggorm_bindings import FileType, SourceAccessor, Stat, Store
from huggorm_generated import AsyncEvalState, AsyncStore
from huggorm_generated._runtime import pooled

DUMMY = "dummy://?read-only=false"


class Tree:
    """`Memory` behind async hooks. `on_read` runs before each file
    read, on the loop."""

    def __init__(self, tree: dict[str, Any], on_read: Callable[[str], Awaitable[None]] | None = None) -> None:
        self.sync = Memory(tree)
        self.on_read = on_read
        self.threads: set[str] = set()

    async def maybe_lstat(self, path: str) -> Stat | None:
        return self.sync.maybe_lstat(path)

    async def read_directory(self, path: str) -> dict[str, FileType | None]:
        return self.sync.read_directory(path)

    async def read_link(self, path: str) -> str:
        return self.sync.read_link(path)

    async def read_file(self, path: str) -> bytes:
        if self.on_read is not None:
            await self.on_read(path)
        return self.sync.read_file(path)


def local_path() -> Any:
    return Store(DUMMY).add_accessor_to_store("source", Memory(SOURCE))


async def evaluated(state: AsyncEvalState, path: Any) -> Any:
    entry = f"{Store(DUMMY).print_store_path(path)}/default.nix"
    return json.loads(await (await state.eval_file(entry)).to_json())


async def test_a_store_reads_an_async_tree() -> None:
    """On a pool thread: the worker waits, and does nothing else."""
    with anyio.fail_after(30):
        got = await AsyncStore(DUMMY).add_accessor_to_store("source", Tree(SOURCE))
    assert got == local_path()


async def test_an_evaluator_reads_an_async_tree() -> None:
    state = AsyncEvalState(AsyncStore(DUMMY))
    with anyio.fail_after(30):
        path = await (await state.mount(Tree(SOURCE))).path()
        assert path == local_path()
        got = await evaluated(state, path)
    assert got["imported"] == 42
    assert got["joined"] == "hello\n"
    await state.aclose()


async def test_pure_evaluation_reads_a_mounted_tree() -> None:
    """Pure mode guards the server's own files, not a mounted tree
    (nixidae/nixidae#738)."""
    state = AsyncEvalState(AsyncStore(DUMMY), {"pure-eval": "true"})
    with anyio.fail_after(30):
        path = await (await state.mount(Memory(SOURCE))).path()
        got = await evaluated(state, path)
        assert got["imported"] == 42
        with pytest.raises(Exception, match=PURE_EVAL):
            await state.eval_expr("builtins.readFile /etc/hostname")
    await state.aclose()


async def test_a_hook_calls_the_state_that_reads_it() -> None:
    """The state's thread waits for the hook, and runs the hook's own
    call on that thread meanwhile."""
    state = AsyncEvalState(AsyncStore(DUMMY))
    answers: list[int] = []

    async def asks(path: str) -> None:
        answers.append(await (await state.eval_expr("1 + 1")).integer())

    with anyio.fail_after(30):
        path = await (await state.mount(Tree(SOURCE, asks))).path()
        assert (await evaluated(state, path))["imported"] == 42
    assert answers and set(answers) == {2}
    await state.aclose()


async def test_a_cancelled_call_stops_its_hook_and_frees_the_state() -> None:
    state = AsyncEvalState(AsyncStore(DUMMY))
    reading = anyio.Event()

    async def hangs(path: str) -> None:
        reading.set()
        await anyio.sleep_forever()

    async def mount() -> None:
        await state.mount(Tree(SOURCE, hangs))

    with anyio.fail_after(30):
        async with anyio.create_task_group() as tg:
            tg.start_soon(mount)
            await reading.wait()
            tg.cancel_scope.cancel()
        assert await (await state.eval_expr("1")).integer() == 1
    await state.aclose()


async def test_a_failing_hook_fails_the_call() -> None:
    async def fails(path: str) -> None:
        raise RuntimeError(f"cannot read {path}")

    with anyio.fail_after(30), pytest.raises(Exception) as caught:
        await AsyncStore(DUMMY).add_accessor_to_store("source", Tree(SOURCE, fails))
    assert "cannot read" in str(caught.value.__cause__)


class _Failing(Memory):
    def read_file(self, path: str) -> bytes:
        raise KeyError(path)


async def test_a_sync_tree_is_awaited_on_the_pool() -> None:
    """`pooled` is `adapt` turned round (nixidae/nixidae#1688): a sync
    tree's hooks run on the shared pool, and a failure is the hook's own."""
    threads: list[str] = []

    class Seen(Memory):
        def read_file(self, path: str) -> bytes:
            threads.append(threading.current_thread().name)
            return super().read_file(path)

    with anyio.fail_after(30):
        assert await pooled(SourceAccessor, Seen(SOURCE)).read_file("/hello.txt") == SOURCE["/hello.txt"]
        with pytest.raises(KeyError, match=r"/hello\.txt"):
            await pooled(SourceAccessor, _Failing(SOURCE)).read_file("/hello.txt")
    assert len(threads) == 1 and threads[0] != threading.current_thread().name
    assert threads[0].startswith("huggorm-pool")
    async_tree = Tree(SOURCE)
    assert pooled(SourceAccessor, async_tree) is async_tree


class BatchedTree(Tree):
    """`Tree`, with the batch hook a program may write."""

    def __init__(self, tree: dict[str, Any]) -> None:
        super().__init__(tree)
        self.batches: list[list[str]] = []

    async def read_files(self, paths: list[str]) -> list[bytes]:
        self.batches.append(paths)
        return [self.sync.read_file(path) for path in paths]


COPY = '(derivation { name = "x"; system = "x"; builder = "/bin/sh"; src = ./.; }).drvPath'


async def copied(store: pathlib.Path, tree: Any, pure: bool = False, shaped: bool = True) -> tuple[Any, list[str]]:
    """Mount `tree` over `store`, with its shape unless not `shaped`,
    copy the whole tree into the store, and answer the copy and each
    file the tree read one at a time."""
    reads: list[str] = []

    async def read(path: str) -> None:
        reads.append(path)

    tree.on_read = read
    state = AsyncEvalState(AsyncStore(str(store)), {"pure-eval": "true"} if pure else {})
    with anyio.fail_after(30):
        if shaped:
            shape = await state.tree_shape(Memory(SOURCE))
            mounted = await state.mount(tree, path=local_path(), shape=shape.chunk_hashes())
            if await mounted.shape_lacking():
                assert await mounted.supply_shape(shape.chunks())
        else:
            await state.mount(tree, path=local_path())
        at = Store(DUMMY).print_store_path(local_path())
        got = json.loads(await (await state.eval_expr(COPY, at)).to_json())
    await state.aclose()
    return got, reads


@pytest.mark.parametrize("pure", [False, True])
async def test_a_copy_asks_an_async_tree_for_its_files_at_once(tmp_path: pathlib.Path, pure: bool) -> None:
    """In pure mode, an access check sits over the store too."""
    plain, _ = await copied(tmp_path / "plain", Tree(SOURCE), pure, shaped=False)
    tree = BatchedTree(SOURCE)
    got, reads = await copied(tmp_path / "shown", tree, pure)
    assert got == plain
    assert reads == []
    assert tree.batches == [["/default.nix", "/hello.txt", "/sub/x.nix"]]


async def test_a_tree_without_the_batch_hook_reads_each_file(tmp_path: pathlib.Path) -> None:
    """The runtime answers the batch with `read_file`, in order, so a
    program need not write it."""
    _, reads = await copied(tmp_path, Tree(SOURCE))
    assert reads == ["/default.nix", "/hello.txt", "/sub/x.nix"]
