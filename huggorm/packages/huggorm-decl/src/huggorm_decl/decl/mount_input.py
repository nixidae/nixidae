"""
huggorm::MountedInput: ``huggorm_decl/cpp/mount_input.hpp``.

What :meth:`EvalState.mount_input` answers: where the input's tree is mounted,
and the input locked (nixidae/nixidae#1668). A VALUE: a store path and an
input, each a value, so it crosses as a copy of both.
"""

from huggorm_decl.decl.fetchers import Input
from huggorm_decl.decl.path import StorePath
from huggorm_dsl.declare import Local, binding, header, produced, reads, wire_value


@produced
@header(Local("huggorm_decl/cpp/mount_input.hpp"))
@binding(cxx="huggorm::MountedInput", threading="pool", blocking=False)
@wire_value()
class MountedInput:
    """An input's tree, mounted on an :class:`EvalState`."""

    @reads("path")
    def path(self) -> StorePath:
        """Where the evaluator shows the tree. With Determinate's lazy
        trees a random path, not the tree's content address."""

    @reads("input")
    def locked_input(self) -> Input:
        """The input locked: what the fetch found, such as the ``rev`` a
        branch points at, plus the ``narHash`` where the lane computes
        one at mount time."""
