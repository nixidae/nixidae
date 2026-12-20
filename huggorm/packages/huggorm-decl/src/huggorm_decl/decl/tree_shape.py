"""
huggorm::TreeShape: ``huggorm_decl/cpp/tree_shape.hpp``.

What :meth:`EvalState.tree_shape` answers: what :meth:`EvalState.mount` takes beside
a tree's accessor, so a server reads only file contents, and only those
it has not read before (nixidae/nixidae#1668). A VALUE.
"""

from huggorm_decl.decl.hash import Hash
from huggorm_dsl.declare import Bint, Bytes, Local, Map, Str, Vec, binding, header, produced, reads, wire_value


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

    @reads("hashes")
    def hashes(self) -> Map[Str, Str]:
        """Each regular file's SHA-256, in hex, by its path in the tree."""

    @reads("chunks")
    def chunks(self) -> Vec[Bytes]:
        """The tree's shape, cut into chunks: each path's type, and a
        regular file's size, executable bit and hash. A state keeps each
        chunk by its hash, so a show sends only those it lacks."""

    @reads("chunkHashes")
    def chunk_hashes(self) -> Vec[Str]:
        """Each chunk's SHA-256, in hex, in the order of :meth:`chunks`."""

    @reads("kept")
    def kept(self) -> Bint:
        """Whether :meth:`EvalState.tree_shape` answered this from its ``shapes``,
        without reading the tree."""
