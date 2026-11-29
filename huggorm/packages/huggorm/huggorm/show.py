"""
A tree this process holds, shown to an evaluator (nixidae/nixidae#1668).

A `Tree` is the client's side: Nix's accessor over a fetched input (a
git commit, or a work tree's commit and its edits), what a mount needs
to read nothing but file contents, and the input locked. `show` mounts
it on a state, in this process or on a server, and the evaluator reads
the tree through the accessor: over a remote link, as callbacks.
"""

from __future__ import annotations

from dataclasses import dataclass

from huggorm_bindings import Input, SourceAccessor, StorePath, TreeShape
from huggorm_generated import AsyncEvalState, AsyncMount


@dataclass(frozen=True, slots=True)
class Tree:
    """A fetched input's tree, described for a mount."""

    accessor: SourceAccessor
    shape: TreeShape
    locked: Input


@dataclass(frozen=True, slots=True)
class Shown:
    """What `show` answers: where the evaluator shows the tree, and the
    input locked, as `EvalState.mount_input` answers both."""

    path: StorePath
    locked: Input
    mount: AsyncMount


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
