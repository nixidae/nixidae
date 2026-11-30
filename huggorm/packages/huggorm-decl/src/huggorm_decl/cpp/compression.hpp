#pragma once
/**
 * Decompression with a ceiling (nixidae/nixidae#1710).
 *
 * A peer's frame decompresses into at most `limit` bytes. Without one,
 * a few kilobytes of zstd grow into all of the process's memory.
 */

#include <cstddef>
#include <memory>
#include <string>
#include <string_view>

#include "nix/util/compression.hh"
#include "nix/util/error.hh"
#include "nix/util/serialise.hh"

namespace huggorm {

struct BoundedSink : nix::Sink
{
    explicit BoundedSink(size_t limit)
        : limit(limit)
    {
    }

    void operator()(std::string_view data) override
    {
        if (data.size() > limit - s.size())
            throw nix::Error("the data decompresses to more than %d bytes", limit);
        s.append(data);
    }

    size_t limit;
    std::string s;
};

/** Nix 2.34 names the algorithm here by its word; later Nix by the enum. */
template<typename Algorithm>
std::unique_ptr<nix::FinishSink> decompressionSink(Algorithm algorithm, nix::Sink & next)
{
    if constexpr (requires { nix::makeDecompressionSink(algorithm, next); })
        return nix::makeDecompressionSink(algorithm, next);
    else
        return nix::makeDecompressionSink(nix::showCompressionAlgo(algorithm), next);
}

} // namespace huggorm
