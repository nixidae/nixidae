"""
An input's tree, shown to an evaluator (nixidae/nixidae#1668).

Three ways the tree reaches the evaluator, and `mounted` picks one:

- `Form.FETCH`: the evaluator fetches the input itself, with
  `EvalState.mount_input`. Nothing crosses back to this process. The
  way for a state in this process, and for a server that can reach the
  input: a forge, a git remote, a tarball URL.
- `Form.CALLBACKS`: this process fetches the input and the evaluator
  reads the tree through callbacks, one round trip for each file it
  reads whose bytes its state lacks. The way for an input on this
  machine's disk, such as a work tree with uncommitted edits, which a
  server cannot reach.
- `Form.CONTENTS`: as `Form.CALLBACKS`, and this process then sends
  the bytes of every file the state lacks in one transfer, so no read
  calls back. It sends files the evaluation may never read.

A `Tree` is this process's side of the last two: Nix's accessor over
the fetched input, what a mount needs to read nothing but file
contents, and the input locked. `show` mounts it.
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

import anyio

from huggorm_bindings import Input, SourceAccessor, StorePath, TreeShape
from huggorm_generated import AsyncEvalState, AsyncMount
from huggorm_generated._runtime import Remote, pooled


class Form(StrEnum):
    FETCH = "fetch"
    CALLBACKS = "callbacks"
    CONTENTS = "contents"


# One `Mount.supply` call's bytes, and the calls in flight at once. A
# file larger than a batch goes in a call of its own.
BATCH: Final = 8 << 20
IN_FLIGHT: Final = 4


@dataclass(frozen=True, slots=True)
class Tree:
    """A fetched input's tree, described for a mount."""

    accessor: SourceAccessor
    shape: TreeShape
    locked: Input


@dataclass(frozen=True, slots=True)
class Shown:
    """Where the evaluator shows the tree, and the input locked, as
    `EvalState.mount_input` answers both. `mount` is the callback mount,
    which a client that reconnects rebinds; a fetched tree has none."""

    path: StorePath
    locked: Input
    mount: AsyncMount | None
    sent: Sent | None = None


@dataclass(frozen=True, slots=True)
class Sent:
    """What `send_lacking` sent: the files the state lacked, their bytes,
    and how many of them the state kept within its budget."""

    files: int
    size: int
    kept: int


def on_this_machine(source: Input) -> bool:
    """Whether `source` names something on this machine's disk, by the
    URL Nix renders for it: `path:`, or a transport of `file`
    (`git+file:`, `file:`, `tarball+file:`)."""
    scheme = urllib.parse.urlsplit(source.to_url_string()).scheme
    return scheme == "path" or scheme.rpartition("+")[2] == "file"


def form_for(state: AsyncEvalState, source: Input) -> Form:
    """How `source` reaches `state`: a state in this process, or a
    server, fetches it, unless it is on this machine's disk and the
    state is on a server."""
    remote = isinstance(state._backend, Remote)
    return Form.CALLBACKS if remote and on_this_machine(source) else Form.FETCH


async def fetched(state: AsyncEvalState, source: Input) -> Tree:
    """Fetch `source` anew on `state`, an `EvalState` in this process,
    and describe its tree. The lock holds the tree's `narHash`, and a
    `narHash` in `source` that differs is refused."""
    accessor = await state.input_accessor(source)
    shape = await state.tree_shape(accessor)
    return Tree(accessor, shape, await state.lock_input(source, shape.nar_hash()))


async def show(state: AsyncEvalState, tree: Tree, *, send: bool = False) -> Shown:
    """Mount `tree` on `state`. The evaluator reads only the files it
    evaluates, and only those whose bytes it has not read before. With
    `send`, this process first sends the bytes the state lacks."""
    shape = tree.shape
    mounted = await state.mount(
        tree.accessor, nar_hash=shape.nar_hash(), listing=shape.listing(), hashes=shape.hashes()
    )
    if not send:
        return Shown(await mounted.path(), tree.locked, mounted)
    # At once: the path and the send need nothing of each other, and on a
    # server each is a round trip.
    path: list[StorePath] = []
    sent: list[Sent] = []

    async def ask_path() -> None:
        path.append(await mounted.path())

    async def ask_sent() -> None:
        sent.append(await send_lacking(mounted, tree))

    async with anyio.create_task_group() as tg:
        tg.start_soon(ask_path)
        tg.start_soon(ask_sent)
    return Shown(path[0], tree.locked, mounted, sent[0])


def batches(contents: Iterable[bytes]) -> Iterator[list[bytes]]:
    """`contents` in lists of up to `BATCH` bytes each, in order."""
    batch: list[bytes] = []
    size = 0
    for data in contents:
        if batch and size + len(data) > BATCH:
            yield batch
            batch, size = [], 0
        batch.append(data)
        size += len(data)
    if batch:
        yield batch


async def send_lacking(mount: AsyncMount, tree: Tree) -> Sent:
    """Send the state behind `mount` the bytes of each file of `tree`
    it lacks, so the evaluator reads none of them back. Each file is
    read through `tree.accessor` on the shared pool, off the loop."""
    lacking = set(await mount.lacking())
    paths: dict[str, str] = {}
    for path, digest in tree.shape.hashes().items():
        if digest in lacking:
            paths.setdefault(digest, path)
    reader = pooled(SourceAccessor, tree.accessor)
    limiter = anyio.CapacityLimiter(IN_FLIGHT)
    read: dict[str, bytes] = {}

    async def read_one(path: str) -> None:
        async with limiter:
            read[path] = await reader.read_file(path)

    async with anyio.create_task_group() as tg:
        for path in paths.values():
            tg.start_soon(read_one, path)
    # In the order of the shape, so the batches do not depend on which
    # read finished first.
    contents = [read[path] for path in paths.values()]
    kept = 0

    async def supply(batch: list[bytes]) -> None:
        nonlocal kept
        async with limiter:
            kept += await mount.supply(batch)

    async with anyio.create_task_group() as tg:
        for batch in batches(contents):
            tg.start_soon(supply, batch)
    return Sent(len(contents), sum(map(len, contents)), kept)


async def mounted(
    state: AsyncEvalState, source: Input, *, here: AsyncEvalState | None = None, form: Form | None = None
) -> Shown:
    """Show `source`'s tree to `state`, in `form`, or the one `form_for`
    picks. `here` is a state in this process, which fetches the input
    for `Form.CALLBACKS`.

    A server that cannot reach an input it was asked to fetch fails as
    `mount_input` fails; nothing falls back to callbacks, so a caller
    that wants them passes `form`."""
    chosen = form or form_for(state, source)
    if chosen is Form.FETCH:
        tree = await state.mount_input(source)
        return Shown(tree.path(), tree.locked_input(), None)
    if here is None:
        raise ValueError(f"showing {source.to_string()} in form {chosen} needs a state in this process")
    return await show(state, await fetched(here, source), send=chosen is Form.CONTENTS)
