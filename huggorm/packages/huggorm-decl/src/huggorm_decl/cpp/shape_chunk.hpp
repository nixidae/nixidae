#pragma once

/**
 * A tree's shape cut into chunks, which a server keeps by their hash
 * (nixidae/nixidae#1707). A client names the chunks and sends only those
 * the server lacks: a tree shown again sends their hashes alone, and a
 * one-file edit sends the one chunk that changed.
 *
 * A chunk is JSON: an array of entries in the NAR listing's order, each
 * `[path, "d"]`, `[path, "f", size, executable, sha256]` or
 * `[path, "l", target]`. A cut follows an entry whose path hashes to a
 * multiple of `shapeCut`, so where a cut falls depends on that entry
 * alone: adding or removing a file changes the chunk that holds it and
 * no other. A cut every fixed number of entries would move every cut
 * after it. nixpkgs (55,623 files) cuts into about 110 chunks.
 */

#include <cstdint>
#include <map>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include <nlohmann/json.hpp>

#include "nix/util/canon-path.hh"
#include "nix/util/error.hh"
#include "nix/util/hash.hh"
#include "nix/util/nar-listing.hh"
#include "nix/util/source-accessor.hh"
#include "nix/util/util.hh"

namespace huggorm {

constexpr unsigned shapeCut = 512;

/** Changes with the entry format or the cut, so a cache of chunks this code did not write misses. */
constexpr uint64_t shapeFormat = 1;

struct ShapeEntry
{
    std::string path;
    nix::SourceAccessor::Type type;
    std::optional<uint64_t> size;
    bool executable = false;
    std::string hash;
    std::string target;
};

inline bool endsChunk(const std::string & path)
{
    auto digest = nix::hashString(nix::HashAlgorithm::SHA256, path);
    return (digest.hash[0] | (unsigned{digest.hash[1]} << 8)) % shapeCut == 0;
}

/** The chunks of the tree `listing` lists, whose regular files hash as `hashes` says. */
inline std::vector<std::string>
cutShape(const nix::NarListing & listing, const std::map<std::string, std::string> & hashes)
{
    std::vector<std::string> chunks;
    auto chunk = nlohmann::json::array();
    auto add = [&](const std::string & path, nlohmann::json entry) {
        chunk.push_back(std::move(entry));
        if (endsChunk(path)) {
            chunks.push_back(chunk.dump());
            chunk = nlohmann::json::array();
        }
    };
    auto walk = [&](auto & self, const nix::CanonPath & at, const nix::NarListing & node) -> void {
        auto path = at.abs();
        std::visit(
            nix::overloaded{
                [&](const nix::NarListing::Regular & file) {
                    nlohmann::json size = nullptr;
                    if (file.contents.fileSize)
                        size = *file.contents.fileSize;
                    add(path, {path, "f", size, file.executable, hashes.at(path)});
                },
                [&](const nix::NarListing::Directory & directory) {
                    add(path, {path, "d"});
                    for (auto & [name, child] : directory.entries)
                        self(self, at / name, child);
                },
                [&](const nix::NarListing::Symlink & link) { add(path, {path, "l", link.target}); },
            },
            node.raw);
    };
    walk(walk, nix::CanonPath::root, listing);
    if (!chunk.empty())
        chunks.push_back(chunk.dump());
    return chunks;
}

/** The entries of `chunk`, as `cutShape` wrote them. */
inline std::vector<ShapeEntry> readChunk(const std::string & chunk)
{
    std::vector<ShapeEntry> entries;
    try {
        for (auto & entry : nlohmann::json::parse(chunk)) {
            auto path = nix::CanonPath(entry.at(0).get<std::string>()).abs();
            auto kind = entry.at(1).get<std::string>();
            if (kind == "d")
                entries.push_back({.path = path, .type = nix::SourceAccessor::tDirectory});
            else if (kind == "f")
                entries.push_back({
                    .path = path,
                    .type = nix::SourceAccessor::tRegular,
                    .size = entry.at(2).is_null() ? std::nullopt : std::optional{entry.at(2).get<uint64_t>()},
                    .executable = entry.at(3).get<bool>(),
                    .hash = entry.at(4).get<std::string>(),
                });
            else if (kind == "l")
                entries.push_back(
                    {.path = path, .type = nix::SourceAccessor::tSymlink, .target = entry.at(2).get<std::string>()});
            else
                throw nix::Error("a shape chunk holds an entry of unknown kind '%s'", kind);
        }
    } catch (nlohmann::json::exception & e) {
        throw nix::Error("a shape chunk is not one `cutShape` wrote: %s", e.what());
    }
    return entries;
}

} // namespace huggorm
