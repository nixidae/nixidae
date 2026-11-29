"""
An input's tree, shown to an evaluator (nixidae/nixidae#1668).

Two ways the tree reaches the evaluator, and `mounted` picks one:

- `Form.FETCH`: the evaluator fetches the input itself, with
  `EvalState.mount_input`. Nothing crosses back to this process. The
  way for a state in this process, and for a server that can reach the
  input: a forge, a git remote, a tarball URL.
- `Form.CALLBACKS`: this process fetches the input and the evaluator
  reads the tree through callbacks. The way for an input on this
  machine's disk, such as a work tree with uncommitted edits, which a
  server cannot reach.

A `Tree` is this process's side of the second: Nix's accessor over the
fetched input, what a mount needs to read nothing but file contents,
and the input locked. `show` mounts it.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from enum import StrEnum

from huggorm_bindings import Input, SourceAccessor, StorePath, TreeShape
from huggorm_generated import AsyncEvalState, AsyncMount
from huggorm_generated._runtime import Remote


class Form(StrEnum):
    FETCH = "fetch"
    CALLBACKS = "callbacks"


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


async def show(state: AsyncEvalState, tree: Tree) -> Shown:
    """Mount `tree` on `state`. The evaluator reads only the files it
    evaluates, and only those whose bytes it has not read before."""
    shape = tree.shape
    mounted = await state.mount(
        tree.accessor, nar_hash=shape.nar_hash(), listing=shape.listing(), hashes=shape.hashes()
    )
    return Shown(await mounted.path(), tree.locked, mounted)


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
        raise ValueError(f"showing {source.to_string()} through callbacks needs a state in this process")
    return await show(state, await fetched(here, source))
