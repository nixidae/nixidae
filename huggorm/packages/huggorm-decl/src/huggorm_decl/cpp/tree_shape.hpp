#pragma once

/**
 * What a client tells an evaluator about a tree it shows through
 * callbacks (nixidae/nixidae#1668): its content address, its shape and
 * each file's hash. A walk, so not a declaration body: a body cannot
 * recurse.
 */

#include <map>
#include <string>
#include <utility>

#include <nlohmann/json.hpp>

#include "huggorm_decl/cpp/file_contents.hpp"
#include "nix/expr/eval.hh"
#include "nix/fetchers/fetch-to-store.hh"
#include "nix/util/hash.hh"
#include "nix/util/nar-listing.hh"
#include "nix/util/source-accessor.hh"
#include "nix/util/source-path.hh"
#include "nix/util/util.hh"

namespace huggorm {

struct TreeShape
{
    nix::Hash narHash;
    std::string listing;
    std::map<std::string, std::string> hashes;
};

inline void hashFiles(
    nix::SourceAccessor & tree,
    const nix::CanonPath & at,
    const nix::NarListing & node,
    std::map<std::string, std::string> & into)
{
    std::visit(
        nix::overloaded{
            [&](const nix::NarListing::Regular &) { into.emplace(at.abs(), FileContents::hashOf(tree.readFile(at))); },
            [&](const nix::NarListing::Directory & directory) {
                for (auto & [name, child] : directory.entries)
                    hashFiles(tree, at / name, child, into);
            },
            [](const nix::NarListing::Symlink &) {},
        },
        node.raw);
}

/**
 * The NAR hash comes from Nix's fetcher cache when `tree` has a
 * fingerprint, so a commit shown again is not hashed again. The file
 * hashes read every file, each time.
 */
inline TreeShape treeShape(nix::EvalState & state, nix::ref<nix::SourceAccessor> tree)
{
    auto listing = nix::listNarDeep(*tree, nix::CanonPath::root);
    std::map<std::string, std::string> hashes;
    hashFiles(*tree, nix::CanonPath::root, listing, hashes);
    auto narHash = nix::fetchToStore2(
                       state.fetchSettings, *state.store, nix::SourcePath{tree}, nix::FetchMode::DryRun, "source")
                       .second;
    return {std::move(narHash), nlohmann::json(listing).dump(), std::move(hashes)};
}

} // namespace huggorm
