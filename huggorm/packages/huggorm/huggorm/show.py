"""
An input's tree, shown to an evaluator (nixidae/nixidae#1668).

Three ways the tree reaches the evaluator, and :func:`mounted` picks one:

- :attr:`Form.FETCH`: the evaluator fetches the input itself, with
  :meth:`EvalState.mount_input`. Nothing crosses back to this process. The
  way for a state in this process, and for a server that can reach the
  input: a forge, a git remote, a tarball URL.
- :attr:`Form.CALLBACKS`: this process fetches the input and the evaluator
  reads the tree through callbacks, one round trip for each file it
  reads whose bytes its state lacks. The way for an input on this
  machine's disk, such as a work tree with uncommitted edits, which a
  server cannot reach. With :class:`Reads`, the record of what earlier
  evaluations read, the show first sends those files in one step.
- :attr:`Form.CONTENTS`: as :attr:`Form.CALLBACKS`, and this process then sends
  the bytes of every file the state lacks in one transfer, so no read
  calls back. It sends files the evaluation may never read.

A :class:`Tree` is this process's side of the last two: Nix's accessor over
the fetched input, what a mount needs to read nothing but file
contents, and the input locked. :func:`show` mounts it.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import urllib.parse
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

import anyio

from huggorm_bindings import FileContents, Input, SourceAccessor, StorePath, TreeShape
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
# nixpkgs' shape is 8.9 MB, and an edit adds about 80 KB of chunks.
SHAPES_BUDGET: Final = 256 << 20


@dataclass(frozen=True, slots=True)
class Tree:
    """A fetched input's tree, described for a mount."""

    accessor: SourceAccessor
    shape: TreeShape
    locked: Input


@dataclass(frozen=True, slots=True)
class Shown:
    """Where the evaluator shows the tree, and the input locked, as
    :meth:`EvalState.mount_input` answers both. *mount* is the callback mount,
    which a client that reconnects rebinds; a fetched tree has none.
    *shape* is the bytes of the shape's chunks the state lacked."""

    path: StorePath
    locked: Input
    mount: AsyncMount | None
    sent: Sent | None = None
    shape: int = 0


@dataclass(frozen=True, slots=True)
class Sent:
    """What :func:`send_lacking` sent: the files the state lacked, their bytes,
    and how many of them the state kept within its budget."""

    files: int
    size: int
    kept: int


def on_this_machine(source: Input) -> bool:
    """Whether *source* names something on this machine's disk, by the
    URL Nix renders for it: ``path:``, or a transport of ``file``
    (``git+file:``, ``file:``, ``tarball+file:``)."""
    scheme = urllib.parse.urlsplit(source.to_url_string()).scheme
    return scheme == "path" or scheme.rpartition("+")[2] == "file"


def form_for(state: AsyncEvalState, source: Input) -> Form:
    """How *source* reaches *state*: a state in this process, or a
    server, fetches it, unless it is on this machine's disk and the
    state is on a server."""
    remote = isinstance(state._backend, Remote)
    return Form.CALLBACKS if remote and on_this_machine(source) else Form.FETCH


async def fetched(state: AsyncEvalState, source: Input, shapes: FileContents | None = None) -> Tree:
    """Fetch *source* anew on *state*, an :class:`EvalState` in this process,
    and describe its tree. The lock holds the tree's ``narHash``, and a
    ``narHash`` in *source* that differs is refused. With *shapes*
    (:func:`shapes_at`), a tree described before is not read again."""
    accessor = await state.input_accessor(source)
    shape = await state.tree_shape(accessor, shapes)
    return Tree(accessor, shape, await state.lock_input(source, shape.nar_hash()))


def shapes_at(directory: pathlib.Path | None = None, budget: int = SHAPES_BUDGET) -> FileContents:
    """Where this machine keeps the shapes of trees it described, by the
    fingerprint Nix's fetcher cache keys on: *directory*, by default
    ``cache_home() / "shapes"``. An unchanged work tree is then described
    without reading its files."""
    return FileContents(directory or cache_home() / "shapes", budget)


async def show(state: AsyncEvalState, tree: Tree, *, send: bool = False, reads: Collection[str] | None = None) -> Shown:
    """Mount *tree* on *state*. The evaluator reads only the files it
    evaluates, and only those whose bytes it has not read before. With
    *send*, this process first sends the bytes of every file the state
    lacks. With *reads*, the paths an earlier evaluation read
    (:class:`Reads`), it sends only those of them the state lacks."""
    if send and reads is not None:
        raise ValueError("a show sends every file the state lacks, or those of `reads`, not both")
    shape = tree.shape
    mounted = await state.mount(tree.accessor, nar_hash=shape.nar_hash(), shape=shape.chunk_hashes())
    sending = send or reads is not None
    among = None if send else sorted(reads or ())
    # At once: each is a round trip on a server, and none needs another's
    # answer when the state holds the whole shape. Without it, the files
    # lacking are asked again once the shape is in.
    path: list[StorePath] = []
    lacking_chunks: list[str] = []
    lacking: list[str] = []

    async def ask_path() -> None:
        path.append(await mounted.path())

    async def ask_chunks() -> None:
        lacking_chunks.extend(await mounted.shape_lacking())

    async def ask_lacking() -> None:
        lacking.extend(await (mounted.lacking() if among is None else mounted.lacking_among(among)))

    async with anyio.create_task_group() as tg:
        tg.start_soon(ask_path)
        tg.start_soon(ask_chunks)
        if sending:
            tg.start_soon(ask_lacking)
    shape_sent = await supply_shape(mounted, tree, lacking_chunks)
    if not sending:
        return Shown(path[0], tree.locked, mounted, shape=shape_sent)
    if lacking_chunks:
        lacking = await (mounted.lacking() if among is None else mounted.lacking_among(among))
    return Shown(path[0], tree.locked, mounted, await send_lacking(mounted, tree, lacking), shape_sent)


async def supply_shape(mount: AsyncMount, tree: Tree, lacking: Collection[str]) -> int:
    """Send the state behind *mount* the chunks of *tree*'s shape named
    in *lacking*, and answer their bytes."""
    if not lacking:
        return 0
    wanted = set(lacking)
    chunks = []
    for chunk, digest in zip(tree.shape.chunks(), tree.shape.chunk_hashes(), strict=True):
        if digest in wanted:
            wanted.discard(digest)
            chunks.append(chunk)
    if not await mount.supply_shape(chunks):
        raise RuntimeError(f"the state lacks part of the shape of {tree.locked.to_string()} after it was sent")
    return sum(map(len, chunks))


def batches(contents: Iterable[bytes]) -> Iterator[list[bytes]]:
    """*contents* in lists of up to :data:`BATCH` bytes each, in order."""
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


async def send_lacking(mount: AsyncMount, tree: Tree, paths: list[str]) -> Sent:
    """Send the state behind *mount* the bytes of each file of *tree* at
    *paths*, the files :meth:`Mount.lacking` names, so the evaluator reads
    none of them back. Each file is read through :attr:`Tree.accessor` on the
    shared pool, off the loop."""
    reader = pooled(SourceAccessor, tree.accessor)
    limiter = anyio.CapacityLimiter(IN_FLIGHT)
    read: dict[str, bytes] = {}

    async def read_one(path: str) -> None:
        async with limiter:
            read[path] = await reader.read_file(path)

    async with anyio.create_task_group() as tg:
        for path in paths:
            tg.start_soon(read_one, path)
    # In the order `lacking` answered, so the batches do not depend on
    # which read finished first.
    contents = [read[path] for path in paths]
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
    state: AsyncEvalState,
    source: Input,
    *,
    here: AsyncEvalState | None = None,
    form: Form | None = None,
    reads: Reads | None = None,
    shapes: FileContents | None = None,
) -> Shown:
    """Show *source*'s tree to *state*, in *form*, or the one :func:`form_for`
    picks. *here* is a state in this process, which fetches the input
    for :attr:`Form.CALLBACKS` and :attr:`Form.CONTENTS`, and describes it once
    with *shapes* (:func:`fetched`). In the callback form, *reads* is the
    record of what evaluations of *source* read: the show sends those
    files at once, and :func:`remember` adds what the next evaluation reads.

    A server that cannot reach an input it was asked to fetch fails as
    :meth:`mount_input` fails; nothing falls back to callbacks, so a caller
    that wants them passes *form*."""
    chosen = form or form_for(state, source)
    if chosen is Form.FETCH:
        there = await state.mount_input(source)
        return Shown(there.path(), there.locked_input(), None)
    if here is None:
        raise ValueError(f"showing {source.to_string()} in form {chosen} needs a state in this process")
    tree = await fetched(here, source, shapes)
    if chosen is Form.CONTENTS:
        return await show(state, tree, send=True)
    return await show(state, tree, reads=await reads.load() if reads is not None else None)


def cache_home() -> pathlib.Path:
    """Where huggorm keeps what it learns on this machine:
    ``$XDG_CACHE_HOME/huggorm``, or ``~/.cache/huggorm``."""
    base = os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache"
    return pathlib.Path(base) / "huggorm"


def record_name(source: Input) -> str:
    """The file a record of *source*'s reads lives in: its URL without
    the query, which names a revision. A new commit of the same
    repository reads mostly the same files."""
    url = urllib.parse.urlsplit(source.to_url_string())._replace(query="", fragment="").geturl()
    return hashlib.sha256(url.encode()).hexdigest() + ".json"


@dataclass(frozen=True, slots=True)
class Reads:
    """What evaluations of one input read, on this machine's disk
    (nixidae/nixidae#1710).

    A client keeps it, not the server: the next show sends these files
    in one step, to a new state or a server that started since, where
    each read would otherwise be a round trip. It names paths only, so
    a file edited since is sent as it is now."""

    file: anyio.Path

    @classmethod
    def of(cls, source: Input, directory: pathlib.Path | None = None) -> Reads:
        """The record of *source* in *directory*, by default
        ``cache_home() / "reads"``."""
        return cls(anyio.Path(directory or cache_home() / "reads") / record_name(source))

    async def load(self) -> frozenset[str]:
        """The recorded paths; none before the first :func:`remember`."""
        try:
            text = await self.file.read_text()
        except FileNotFoundError:
            return frozenset()
        paths: list[str] = json.loads(text)
        return frozenset(paths)

    async def save(self, paths: Collection[str]) -> None:
        """Replace the record with *paths*. A reader sees the old record
        or the new one, never part of either."""
        await self.file.parent.mkdir(parents=True, exist_ok=True)
        partial = self.file.with_name(f"{self.file.name}.{os.getpid()}")
        await partial.write_text(json.dumps(sorted(paths)))
        await partial.rename(self.file)


async def remember(reads: Reads, tree: Tree, shown: Shown) -> frozenset[str]:
    """Add to *reads* what the evaluator read of *tree* through
    *shown*'s mount, and answer the record. A recorded path the tree
    no longer has drops out."""
    if shown.mount is None:
        raise ValueError("a tree the server fetched itself was read through no mount of this process")
    kept = (await reads.load()).intersection(tree.shape.hashes())
    record = kept.union(await shown.mount.read_paths())
    await reads.save(record)
    return record
