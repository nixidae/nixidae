#pragma once
/**
 * A `nix::SourceAccessor` that Python implements (nixidae/nixidae#737).
 *
 * One class serves both directions, as `Sink` and `Source` do. A Python
 * subclass is a file tree Nix reads: the evaluator, `addToStore` and a
 * NAR dump all read through its hooks. A wrapper over an accessor Nix
 * made is what Python reads a Nix tree with: its hooks forward to that
 * accessor. A subclass made over another accessor forwards what it does
 * not override, and `super()` reaches the one below.
 *
 * The hooks take a path as the absolute string `CanonPath::abs()`
 * gives, so the trampoline needs no `CanonPath` type.
 */

#include <ctime>
#include <filesystem>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

#include "nix/util/error.hh"
#include "nix/util/serialise.hh"
#include "huggorm_decl/cpp/file_contents.hpp"
#include "nix/store/path.hh"
#include "nix/util/nar-listing.hh"
#include "nix/util/source-accessor.hh"
#include "nix/util/util.hh"

namespace huggorm {

/**
 * Nix 2.35 gives `SourceAccessor` a private pure `anchor()`. Private,
 * so no expression names it; but a class that implements every other
 * pure virtual is still abstract exactly when Nix has it.
 */
struct AccessorProbe : nix::SourceAccessor
{
    void readFile(const nix::CanonPath &, nix::Sink &, nix::fun<void(uint64_t)>) override {}

    std::optional<Stat> maybeLstat(const nix::CanonPath &) override
    {
        return std::nullopt;
    }

    DirEntries readDirectory(const nix::CanonPath &) override
    {
        return {};
    }

    std::string readLink(const nix::CanonPath &) override
    {
        return {};
    }
};

template<typename Base>
struct AnchoredAccessor : Base
{
private:
    void anchor() override {}
};

using AnchorBase = std::conditional_t<
    std::is_abstract_v<AccessorProbe>,
    AnchoredAccessor<nix::SourceAccessor>,
    nix::SourceAccessor>;

/**
 * Where a wrapper that adds nothing forwards a virtual only some lanes
 * have. `forward_` is the accessor it wraps, or null for a subclass.
 */
template<typename Base>
struct Forwarder : Base
{
protected:
    std::shared_ptr<nix::SourceAccessor> forward_;
};

/**
 * Determinate Nix gives `SourceAccessor` a virtual `getProvenance`. Every
 * name here depends on `Accessor`, so a lane without it never compiles
 * the body: the layer is only named there, not instantiated.
 */
template<typename Accessor, typename Base>
struct ProvenanceForwarder : Forwarder<Base>
{
    auto getProvenance(const nix::CanonPath & path)
        -> decltype(std::declval<Accessor &>().getProvenance(path)) override
    {
        Accessor * below = this->forward_.get();
        return below ? below->getProvenance(path) : Base::getProvenance(path);
    }
};

template<typename Accessor>
concept HasProvenance = requires(Accessor & a, const nix::CanonPath & p) { a.getProvenance(p); };

using AccessorBase = std::conditional_t<
    HasProvenance<nix::SourceAccessor>,
    ProvenanceForwarder<nix::SourceAccessor, AnchorBase>,
    Forwarder<AnchorBase>>;

class SourceAccessor : public AccessorBase
{
public:
    SourceAccessor() = default;

    /**
     * A wrapper over an accessor Nix made, for Python to read it with. It
     * adds nothing, so it answers for the tree as `below` does: the same
     * fingerprint, the same display of a path, the same physical path.
     * Without the fingerprint, `fetchToStore` hashes a git commit again on
     * every mount, where Nix's own mount hits its fetcher cache.
     */
    explicit SourceAccessor(std::shared_ptr<nix::SourceAccessor> below)
        : below_(std::move(below))
    {
        forward_ = below_;
    }

    /**
     * A subclass over `below`, or over nothing. Never transparent: a
     * subclass may hide or change a file, and a fingerprint it inherited
     * would name a tree it does not show. `fetchToStore` writes the hash
     * of what it read under that fingerprint, into the fetcher cache that
     * every later Nix process trusts.
     */
    explicit SourceAccessor(const std::optional<std::shared_ptr<SourceAccessor>> & below)
        : below_(below.value_or(nullptr))
    {
    }

    std::pair<nix::CanonPath, std::optional<std::string>> getFingerprint(const nix::CanonPath & path) override
    {
        return forward_ ? forward_->getFingerprint(path) : AccessorBase::getFingerprint(path);
    }

    std::string showPath(const nix::CanonPath & path) override
    {
        return forward_ ? forward_->showPath(path) : AccessorBase::showPath(path);
    }

    std::optional<std::filesystem::path> getPhysicalPath(const nix::CanonPath & path) override
    {
        return forward_ ? forward_->getPhysicalPath(path) : AccessorBase::getPhysicalPath(path);
    }

    std::optional<time_t> getLastModified() override
    {
        return forward_ ? forward_->getLastModified() : AccessorBase::getLastModified();
    }

    virtual ~SourceAccessor() = default;

    virtual std::optional<Stat> maybe_lstat(const std::string & path)
    {
        return below("maybe_lstat").maybeLstat(nix::CanonPath(path));
    }

    virtual DirEntries read_directory(const std::string & path)
    {
        return below("read_directory").readDirectory(nix::CanonPath(path));
    }

    virtual std::string read_link(const std::string & path)
    {
        return below("read_link").readLink(nix::CanonPath(path));
    }

    virtual std::string read_file(const std::string & path)
    {
        return below("read_file").readFile(nix::CanonPath(path));
    }

    std::optional<Stat> maybeLstat(const nix::CanonPath & path) override
    {
        return maybe_lstat(path.abs());
    }

    DirEntries readDirectory(const nix::CanonPath & path) override
    {
        return read_directory(path.abs());
    }

    std::string readLink(const nix::CanonPath & path) override
    {
        return read_link(path.abs());
    }

    /** Nix wants the size before the first byte, so the hook answers the whole file. */
    void readFile(const nix::CanonPath & path, nix::Sink & sink, nix::fun<void(uint64_t)> sizeCallback) override
    {
        auto data = read_file(path.abs());
        sizeCallback(data.size());
        sink(data);
    }

private:
    nix::SourceAccessor & below(const char * hook) const
    {
        if (!below_)
            throw nix::Error("this SourceAccessor has nothing below it: a subclass overrides '%s'", hook);
        return *below_;
    }

    std::shared_ptr<nix::SourceAccessor> below_;
};

/**
 * One mount point in an EvalState's store filesystem, whose tree can be
 * replaced (nixidae/nixidae#738).
 *
 * Nix's mount table keeps the first accessor at a path:
 * `MountedSourceAccessor::mount` is `emplace`, and nothing unmounts. So
 * huggorm mounts this forwarder once and swaps what it forwards to. A
 * client that lost its connection reconnects, claims the state, and
 * rebinds the mount to its new accessor; the evaluator keeps its work.
 *
 * Reads take a copy of the target under the lock and run outside it, so
 * a rebind never waits for a read that is blocked on a client.
 *
 * Every answer is kept. The store path names the tree's content, so an
 * answer never goes stale, and a rebind keeps them: the new tree is the
 * same one. Nix caches no accessor read itself, so without this each
 * re-run of `readDir`, `pathExists` or `readFile` is one more round trip
 * to a remote client. A failure is not kept: a read through a dead
 * client succeeds after a rebind. File bytes live in the state's
 * `FileContents`, which every mount on the state shares; the mount keeps
 * each file's hash.
 */
class Mount : public AccessorBase
{
public:
    Mount(
        nix::StorePath path,
        std::shared_ptr<nix::SourceAccessor> target,
        bool mounted,
        std::shared_ptr<FileContents> contents)
        : path_(std::move(path))
        , mounted_(mounted)
        , target_(std::move(target))
        , contents_(std::move(contents))
    {
    }

    const nix::StorePath & path() const
    {
        return path_;
    }

    /** False when the store already held the path: the evaluator reads the store's copy, not this. */
    bool isMounted() const
    {
        return mounted_;
    }

    void rebind(std::shared_ptr<nix::SourceAccessor> target)
    {
        std::lock_guard lock(mutex_);
        target_ = std::move(target);
    }

    /**
     * Learn the whole tree's shape from `listing`, a NAR listing of its
     * root, so `lstat`, directory listings and links need no read. The
     * listing is complete: a path it lacks does not exist. TRUSTED, as
     * the store path is: a wrong one shows the evaluator a wrong tree.
     */
    void learn(const nix::NarListing & listing)
    {
        std::lock_guard lock(mutex_);
        learnAt(nix::CanonPath::root, listing);
        complete_ = true;
    }

    std::optional<Stat> maybeLstat(const nix::CanonPath & path) override
    {
        return kept(stats_, path, [&]() -> std::optional<Stat> {
            if (completeNow())
                return std::nullopt;
            return target()->maybeLstat(path);
        });
    }

    DirEntries readDirectory(const nix::CanonPath & path) override
    {
        return kept(directories_, path, [&] { return target()->readDirectory(path); });
    }

    std::string readLink(const nix::CanonPath & path) override
    {
        return kept(links_, path, [&] { return target()->readLink(path); });
    }

    /**
     * Learn each file's SHA-256 (hex) by its path in the tree, so a file
     * whose bytes the state already holds is not read. A file read
     * whose bytes hash otherwise is refused: the tree behind the
     * accessor is not the one the store path names any more.
     */
    template<typename Map>
    void learnHashes(const Map & hashes)
    {
        std::lock_guard lock(mutex_);
        for (auto & [path, hash] : hashes) {
            shown_.insert_or_assign(nix::CanonPath(path).abs(), hash);
            shownHashes_.insert(hash);
        }
    }

    /** The shown files whose bytes the state does not hold, one path for each content. */
    std::vector<std::string> lacking() const
    {
        std::lock_guard lock(mutex_);
        Lacking missing{*contents_};
        for (auto & [path, hash] : shown_)
            missing.add(path, hash);
        return std::move(missing.paths);
    }

    /** As `lacking`, of `among` only. A path the tree does not show is not lacking. */
    std::vector<std::string> lackingAmong(const std::vector<std::string> & among) const
    {
        std::lock_guard lock(mutex_);
        Lacking missing{*contents_};
        for (auto & path : among) {
            auto abs = nix::CanonPath(path).abs();
            if (auto i = shown_.find(abs); i != shown_.end())
                missing.add(abs, i->second);
        }
        return std::move(missing.paths);
    }

    /**
     * Keep `data` in the state, as a read through the tree would, and
     * answer whether the state holds it now: past its budget it does
     * not. Bytes that are no shown file are refused, so a client can
     * add only what the tree it showed holds.
     */
    bool supply(std::string data)
    {
        auto hash = FileContents::hashOf(data);
        {
            std::lock_guard lock(mutex_);
            if (!shownHashes_.contains(hash))
                throw nix::Error("bytes that hash to %s are no file shown at '%s'", hash, path_.to_string());
        }
        contents_->keep(std::move(data));
        return contents_->holds(hash);
    }

    /**
     * Every path the evaluator read the bytes of, whether the state held
     * them or not. A record of misses alone would be empty after a show
     * whose bytes were all held, and the show after that cold again.
     */
    std::vector<std::string> readPaths() const
    {
        std::lock_guard lock(mutex_);
        return {read_.begin(), read_.end()};
    }

    void readFile(const nix::CanonPath & path, nix::Sink & sink, nix::fun<void(uint64_t)> sizeCallback) override
    {
        {
            std::lock_guard lock(mutex_);
            read_.insert(path.abs());
        }
        std::optional<std::string> data;
        auto shown = find(shown_, path);
        if (auto known = shown ? shown : find(hashes_, path))
            data = contents_->find(*known);
        if (!data) {
            nix::StringSink collected;
            target()->readFile(path, collected, [](uint64_t) {});
            auto hash = contents_->keep(collected.s);
            if (shown && hash != *shown)
                throw nix::Error(
                    "'%s' in '%s' changed after its tree was shown: its hash was %s, its bytes hash to %s",
                    path.abs(),
                    path_.to_string(),
                    *shown,
                    hash);
            std::lock_guard lock(mutex_);
            hashes_.insert_or_assign(path.abs(), hash);
            data = std::move(collected.s);
        }
        sizeCallback(data->size());
        sink(*data);
    }

private:
    struct Lacking
    {
        const FileContents & contents;
        std::set<std::string> seen;
        std::vector<std::string> paths;

        void add(const std::string & path, const std::string & hash)
        {
            if (!contents.holds(hash) && seen.insert(hash).second)
                paths.push_back(path);
        }
    };

    std::shared_ptr<nix::SourceAccessor> target() const
    {
        std::lock_guard lock(mutex_);
        return target_;
    }

    bool completeNow() const
    {
        std::lock_guard lock(mutex_);
        return complete_;
    }

    void learnAt(const nix::CanonPath & at, const nix::NarListing & node)
    {
        std::visit(
            nix::overloaded{
                [&](const nix::NarListing::Regular & file) {
                    stats_.insert_or_assign(
                        at.abs(), Stat{.type = tRegular, .fileSize = file.contents.fileSize, .isExecutable = file.executable});
                },
                [&](const nix::NarListing::Directory & directory) {
                    stats_.insert_or_assign(at.abs(), Stat{.type = tDirectory});
                    DirEntries entries;
                    for (auto & [name, child] : directory.entries) {
                        entries.emplace(name, typeOf(child));
                        learnAt(at / name, child);
                    }
                    directories_.insert_or_assign(at.abs(), std::move(entries));
                },
                [&](const nix::NarListing::Symlink & link) {
                    stats_.insert_or_assign(at.abs(), Stat{.type = tSymlink});
                    links_.insert_or_assign(at.abs(), link.target);
                },
            },
            node.raw);
    }

    static Type typeOf(const nix::NarListing & node)
    {
        return std::visit(
            nix::overloaded{
                [](const nix::NarListing::Regular &) { return tRegular; },
                [](const nix::NarListing::Directory &) { return tDirectory; },
                [](const nix::NarListing::Symlink &) { return tSymlink; },
            },
            node.raw);
    }

    template<typename T>
    std::optional<T> find(const std::map<std::string, T> & from, const nix::CanonPath & path) const
    {
        std::lock_guard lock(mutex_);
        auto i = from.find(path.abs());
        if (i == from.end())
            return std::nullopt;
        return i->second;
    }

    template<typename T, typename Read>
    T kept(std::map<std::string, T> & into, const nix::CanonPath & path, Read read)
    {
        if (auto found = find(into, path))
            return *found;
        // Outside the lock: the read may wait on a remote client.
        T answer = read();
        std::lock_guard lock(mutex_);
        into.emplace(path.abs(), answer);
        return answer;
    }

    nix::StorePath path_;
    bool mounted_;
    mutable std::mutex mutex_;
    std::shared_ptr<nix::SourceAccessor> target_;
    std::map<std::string, std::optional<Stat>> stats_;
    std::map<std::string, DirEntries> directories_;
    std::map<std::string, std::string> links_;
    // Path -> SHA-256 of its bytes, which live in `contents_`: the hashes
    // a caller showed, which a read must match, and the ones this mount
    // computed of bytes it read, which a later read of a live tree such
    // as havsorm's need not match.
    std::map<std::string, std::string> shown_;
    std::set<std::string> shownHashes_;
    std::map<std::string, std::string> hashes_;
    std::set<std::string> read_;
    std::shared_ptr<FileContents> contents_;
    bool complete_ = false;
};

} // namespace huggorm
