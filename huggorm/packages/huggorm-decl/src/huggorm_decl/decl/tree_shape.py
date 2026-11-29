"""
huggorm::TreeShape: `huggorm_decl/cpp/tree_shape.hpp`.

What `EvalState.tree_shape` answers: the three things `EvalState.mount`
takes beside a tree's accessor, so a server reads only file contents,
and only those it has not read before (nixidae/nixidae#1668). A VALUE.
"""

from huggorm_decl.decl.hash import Hash
from huggorm_dsl.declare import Local, Map, Str, binding, header, produced, reads, wire_value


@produced
@header(Local("huggorm_decl/cpp/tree_shape.hpp"))
@binding(cxx="huggorm::TreeShape", threading="pool", blocking=False)
@wire_value()
class TreeShape:
    """A tree, described for an evaluator that reads it through callbacks."""

    @reads("narHash")
    def nar_hash(self) -> Hash:
        """The SHA-256 of the tree's NAR: its content address, from which
        each store names its own path."""

    @reads("listing")
    def listing(self) -> Str:
        """The tree's NAR listing as JSON, as `SourceAccessor.list_nar("/",
        recursive=True)` gives it."""

    @reads("hashes")
    def hashes(self) -> Map[Str]:
        """Each regular file's SHA-256, in hex, by its path in the tree."""
