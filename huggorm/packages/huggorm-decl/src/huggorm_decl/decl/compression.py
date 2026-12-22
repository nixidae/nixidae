"""
Compression: ``nix/util/compression.hh``.

What a binary cache stores a NAR in, and what huggorm compresses a
large frame with (nixidae/nixidae#1710): one implementation on every
Python the bindings build for.
"""

from huggorm_decl.decl.words import CompressionAlgorithm
from huggorm_dsl.declare import (
    U64,
    Bytes,
    Cxx,
    Local,
    blocks,
    needs,
    threading,
)


@needs(Local("nix/util/compression.hh"))
@threading("pool")
@blocks
def compress(algorithm: CompressionAlgorithm, data: Bytes) -> Bytes:
    """*data* compressed with *algorithm*, at its default level.

    BLOCKS: it compresses all of *data*."""
    Cxx("return nix::compress(algorithm, std::string_view(data.c_str(), data.size()));")


@needs(Local("huggorm_decl/cpp/compression.hpp"))
@threading("pool")
@blocks
def decompress(algorithm: CompressionAlgorithm, data: Bytes, limit: U64) -> Bytes:
    """*data* decompressed with *algorithm*. Raises when the result is
    over *limit* bytes, before it holds more than that.

    BLOCKS: it decompresses all of *data*."""
    Cxx("""
        huggorm::BoundedSink out{limit};
        auto sink = huggorm::decompressionSink(algorithm, out);
        (*sink)(std::string_view(data.c_str(), data.size()));
        sink->finish();
        return std::move(out.s);
    """)
