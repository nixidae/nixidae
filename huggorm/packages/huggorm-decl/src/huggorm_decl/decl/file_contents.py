"""
File contents by hash: ``huggorm_decl/cpp/file_contents.hpp``.

What a state's mounts have read. A state makes its own in memory; a
server passes each new state the one on disk that belongs to the
principal the connection logged in as.
"""

from huggorm_dsl.declare import (
    U64,
    Bint,
    Local,
    Path,
    Str,
    binding,
    header,
    in_process,
    supplied,
)


@in_process
@supplied
@header(Local("huggorm_decl/cpp/file_contents.hpp"))
@binding(cxx="huggorm::FileContents", holder="shared_ptr", threading="pool", blocking=True)
class FileContents:
    """File contents kept on disk in *directory*, by their SHA-256.

    Bytes read back are hashed again, and a file whose bytes do not
    match answers nothing. Past *budget* bytes the least recently used
    files go. The directory is made and read at first use, and a write
    that fails keeps nothing and warns once."""

    def __init__(self, directory: Path, budget: U64) -> None:
        """Nothing is read or written until a state uses it."""

    def holds(self, hash: Str) -> Bint:
        """Whether the bytes whose SHA-256 is *hash* (base16) are kept."""
