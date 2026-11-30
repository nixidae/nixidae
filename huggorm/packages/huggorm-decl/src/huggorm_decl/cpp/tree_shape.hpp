#pragma once

/**
 * What a client tells an evaluator about a tree it shows through
 * callbacks (nixidae/nixidae#1668): its content address, each file's
 * hash, and its shape in chunks (`shape_chunk.hpp`). A walk, so not a
 * declaration body: a body cannot recurse.
 */

#include <map>
#include <string>
#include <utility>
#include <vector>

#include "huggorm_decl/cpp/file_contents.hpp"
#include "huggorm_decl/cpp/shape_chunk.hpp"
#include "huggorm_decl/cpp/source_accessor.hpp"
#include "nix/expr/eval.hh"
#include "nix/fetchers/fetch-to-store.hh"
#include "nix/util/hash.hh"
#include "nix/util/nar-listing.hh"
#include "nix/util/serialise.hh"
#include "nix/util/source-accessor.hh"
#include "nix/util/source-path.hh"
#include "nix/util/strings.hh"
#include "nix/util/util.hh"

namespace huggorm {

struct TreeShape
{
    nix::Hash narHash;
    std::map<std::string, std::string> hashes;
    std::vector<std::string> chunks;
    std::vector<std::string> chunkHashes;
    bool kept = false;
};

inline void hashFiles(
    nix::SourceAccessor & tree,
    const nix::CanonPath & at,
    const nix::NarListing & node,
    std::map<std::string, std::string> & into)
{
    std::visit(
        nix::overloaded{
            [&](const nix::NarListing::Regular &) {
                if (!into.contains(at.abs()))
                    into.emplace(at.abs(), FileContents::hashOf(tree.readFile(at)));
            },
            [&](const nix::NarListing::Directory & directory) {
                for (auto & [name, child] : directory.entries)
                    hashFiles(tree, at / name, child, into);
            },
            [](const nix::NarListing::Symlink &) {},
        },
        node.raw);
}

/**
 * `below`, hashing each file it reads. It shows the same tree, so it
 * answers with `below`'s fingerprint, and Nix's fetcher cache still
 * holds its NAR hash.
 */
struct HashingAccessor : AccessorBase
{
    explicit HashingAccessor(std::shared_ptr<nix::SourceAccessor> below)
    {
        forward_ = std::move(below);
    }

    std::map<std::string, std::string> hashes;

    std::pair<nix::CanonPath, std::optional<std::string>> getFingerprint(const nix::CanonPath & path) override
    {
        return forward_->getFingerprint(path);
    }

    std::string showPath(const nix::CanonPath & path) override
    {
        return forward_->showPath(path);
    }

    std::optional<std::filesystem::path> getPhysicalPath(const nix::CanonPath & path) override
    {
        return forward_->getPhysicalPath(path);
    }

    std::optional<time_t> getLastModified() override
    {
        return forward_->getLastModified();
    }

    std::optional<Stat> maybeLstat(const nix::CanonPath & path) override
    {
        return forward_->maybeLstat(path);
    }

    DirEntries readDirectory(const nix::CanonPath & path) override
    {
        return forward_->readDirectory(path);
    }

    std::string readLink(const nix::CanonPath & path) override
    {
        return forward_->readLink(path);
    }

    void readFile(const nix::CanonPath & path, nix::Sink & sink, nix::fun<void(uint64_t)> sizeCallback) override
    {
        nix::HashSink hashed{nix::HashAlgorithm::SHA256};
        nix::TeeSink both{sink, hashed};
        forward_->readFile(path, both, sizeCallback);
        hashes.insert_or_assign(path.abs(), hashed.finish().hash.to_string(nix::HashFormat::Base16, false));
    }
};

/**
 * The NAR hash comes from Nix's fetcher cache when `tree` has a
 * fingerprint, so a tree shown again is not dumped again. Without it,
 * the dump hashes each file as it reads it, so each file is read once;
 * with it, each file is read once to hash it.
 */
inline TreeShape describeTree(nix::EvalState & state, nix::ref<nix::SourceAccessor> tree)
{
    auto listing = nix::listNarDeep(*tree, nix::CanonPath::root);
    auto hashing = nix::make_ref<HashingAccessor>(tree.get_ptr());
    auto narHash = nix::fetchToStore2(
                       state.fetchSettings, *state.store, nix::SourcePath{hashing}, nix::FetchMode::DryRun, "source")
                       .second;
    auto hashes = std::move(hashing->hashes);
    hashFiles(*tree, nix::CanonPath::root, listing, hashes);
    auto chunks = cutShape(listing, hashes);
    std::vector<std::string> chunkHashes;
    for (auto & chunk : chunks)
        chunkHashes.push_back(FileContents::hashOf(chunk));
    return {std::move(narHash), std::move(hashes), std::move(chunks), std::move(chunkHashes), false};
}

/**
 * The shape `shapes` keeps under `key`: the NAR hash in SRI on the first
 * line, then each chunk's hash. None when the record or a chunk is gone
 * or does not read back, so a damaged cache only costs a describe.
 */
inline std::optional<TreeShape> keptShape(const FileContents & shapes, const std::string & key)
{
    auto record = shapes.named(key);
    if (!record)
        return std::nullopt;
    auto lines = nix::tokenizeString<std::vector<std::string>>(*record, "\n");
    if (lines.empty())
        return std::nullopt;
    try {
        TreeShape shape{.narHash = nix::Hash::parseSRI(lines[0]), .kept = true};
        for (size_t i = 1; i < lines.size(); ++i) {
            auto chunk = shapes.find(lines[i]);
            if (!chunk)
                return std::nullopt;
            for (auto & entry : readChunk(*chunk))
                if (entry.type == nix::SourceAccessor::tRegular)
                    shape.hashes.insert_or_assign(entry.path, entry.hash);
            shape.chunkHashes.push_back(lines[i]);
            shape.chunks.push_back(std::move(*chunk));
        }
        return shape;
    } catch (nix::Error &) {
        return std::nullopt;
    }
}

/**
 * `describeTree`, kept in `shapes` under the tree's fingerprint: the
 * fingerprint Nix's fetcher cache trusts for the NAR hash names the
 * whole tree, so it names its shape too. A tree without one is
 * described each call.
 */
inline TreeShape
treeShape(nix::EvalState & state, nix::ref<nix::SourceAccessor> tree, std::shared_ptr<FileContents> shapes)
{
    auto fingerprint = tree->getFingerprint(nix::CanonPath::root).second;
    if (!shapes || !fingerprint)
        return describeTree(state, tree);
    auto key = "shape " + std::to_string(shapeFormat) + " " + *fingerprint;
    if (auto kept = keptShape(*shapes, key))
        return std::move(*kept);
    auto shape = describeTree(state, tree);
    auto record = shape.narHash.to_string(nix::HashFormat::SRI, true);
    for (size_t i = 0; i < shape.chunks.size(); ++i) {
        shapes->keep(shape.chunks[i]);
        record += "\n" + shape.chunkHashes[i];
    }
    shapes->name(key, record);
    return shape;
}

} // namespace huggorm
