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

#include <algorithm>
#include <ctime>
#include <filesystem>
#include <functional>
#include <future>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

#include "nix/util/error.hh"
#include "nix/util/serialise.hh"
#include "huggorm_decl/cpp/file_contents.hpp"
#include "huggorm_decl/cpp/shape_chunk.hpp"
#include "nix/store/path.hh"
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

/**
 * Nix 2.37 dumps a NAR through a virtual `dumpPath` that also takes
 * `useCaseHack`, and its three-argument one only forwards. Earlier Nix
 * has the three-argument one alone, and virtual. A subclass that hooks
 * the dump implements `beforeDump` on the layer its lane has.
 */
template<typename Accessor>
concept DumpsWithCaseHack = requires(Accessor & a, const nix::CanonPath & p, nix::Sink & s, nix::PathFilter & f) {
    a.dumpPath(p, s, f, true);
};

template<typename Base>
struct DumpHook : Base
{
    void dumpPath(const nix::CanonPath & path, nix::Sink & sink, nix::PathFilter & filter) override
    {
        beforeDump(path, filter);
        Base::dumpPath(path, sink, filter);
    }

protected:
    virtual void beforeDump(const nix::CanonPath & path, nix::PathFilter & filter) = 0;
};

template<typename Base>
struct CaseHackDumpHook : Base
{
    using Base::dumpPath;

    void dumpPath(const nix::CanonPath & path, nix::Sink & sink, nix::PathFilter & filter, bool useCaseHack) override
    {
        beforeDump(path, filter);
        Base::dumpPath(path, sink, filter, useCaseHack);
    }

protected:
    virtual void beforeDump(const nix::CanonPath & path, nix::PathFilter & filter) = 0;
};

/**
 * A directory entry's name as `DirEntries` keys it: a `std::string`, and
 * a `nix::Filename` from Nix 2.37. A template, so a lane never compiles
 * the arm its key type lacks.
 */
template<typename Key = nix::SourceAccessor::DirEntries::key_type>
Key entry_name(std::string_view name)
{
    if constexpr (std::is_same_v<Key, std::string>)
        return std::string{name};
    else
        return Key::fromStringThrowing(std::string{name});
}

using DumpHookBase = std::conditional_t<
    DumpsWithCaseHack<nix::SourceAccessor>,
    CaseHackDumpHook<AccessorBase>,
    DumpHook<AccessorBase>>;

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

    virtual std::vector<std::string> read_files(const std::vector<std::string> & paths)
    {
        std::vector<std::string> contents;
        contents.reserve(paths.size());
        for (auto & path : paths)
            contents.push_back(read_file(path));
        return contents;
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
class Mount : public DumpHookBase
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
     * Show the tree's shape as the hashes of its chunks
     * (`shape_chunk.hpp`), in order. The chunks the state holds are taken
     * now; `shapeLacking` names the rest, and `supplyShape` takes them.
     * Once every chunk is in, the mount knows each path's type, each
     * directory's entries, each link's target and each file's hash, so
     * only file contents are read, and a path the shape lacks does not
     * exist. Until then the tree answers. A file whose bytes hash
     * otherwise than the shape says is refused: the tree behind the
     * accessor is not the one the store path names any more. TRUSTED,
     * as the store path is: a wrong shape shows the evaluator a wrong
     * tree.
     *
     * A mount that knows its shape keeps it: the path names the content,
     * so a show again at the path shows the same shape.
     */
    void showShape(const std::vector<std::string> & chunks)
    {
        {
            std::lock_guard lock(mutex_);
            if (complete_)
                return;
            chunks_ = chunks;
            held_.clear();
        }
        // Outside the lock: a store on disk reads and hashes each chunk.
        std::map<std::string, std::string> found;
        for (auto & hash : chunks)
            if (auto data = contents_->find(hash))
                found.emplace(hash, std::move(*data));
        std::lock_guard lock(mutex_);
        held_.merge(found);
        learnShape();
    }

    /** The hashes of the shape's chunks the mount has not taken, each once. */
    std::vector<std::string> shapeLacking() const
    {
        std::lock_guard lock(mutex_);
        std::set<std::string> seen;
        std::vector<std::string> lacking;
        if (complete_)
            return lacking;
        for (auto & hash : chunks_)
            if (!held_.contains(hash) && seen.insert(hash).second)
                lacking.push_back(hash);
        return lacking;
    }

    /**
     * Take `data`, a chunk of the shape shown, and keep it in the state
     * for later shows. Answers whether the mount knows the whole shape
     * now. Bytes that are no chunk shown are refused.
     */
    bool supplyShape(std::string data)
    {
        auto hash = FileContents::hashOf(data);
        {
            std::lock_guard lock(mutex_);
            if (complete_)
                return true;
            if (std::find(chunks_.begin(), chunks_.end(), hash) == chunks_.end())
                throw nix::Error("bytes that hash to %s are no chunk of the shape shown at '%s'", hash, path_.to_string());
        }
        contents_->keep(data);
        std::lock_guard lock(mutex_);
        held_.insert_or_assign(hash, std::move(data));
        learnShape();
        return complete_;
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
        if (!data)
            data = readOnce(path, shown);
        sizeCallback(data->size());
        sink(*data);
    }

    /**
     * Nix dumps a tree to copy it into a store or to hash it, and reads
     * every file it keeps. With the shape known, the files the state
     * lacks come from a huggorm tree in a few `read_files` calls, not in
     * one call each. The filter runs here as the dump runs it, so a file
     * it leaves out is not read; a Nix filter so runs twice for a path.
     */
    void beforeDump(const nix::CanonPath & path, nix::PathFilter & filter) override
    {
        readAllUnder(path, filter);
    }

private:
    /** Under a frame of the wire (256 MiB), with room for the encoding. */
    static constexpr uint64_t batchBytes = 64 << 20;

    struct Wanted
    {
        std::string path;
        std::string hash;
        uint64_t size;
    };

    void readAllUnder(const nix::CanonPath & path, nix::PathFilter & filter)
    {
        auto tree = std::dynamic_pointer_cast<huggorm::SourceAccessor>(target());
        if (!tree || !completeNow())
            return;
        std::set<std::string> seen;
        std::vector<Wanted> wanted;
        // No lock across the walk: a Nix filter reads this tree.
        std::function<void(const nix::CanonPath &)> walk = [&](const nix::CanonPath & at) {
            auto stat = find(stats_, at);
            if (!stat || !*stat)
                return;
            if ((*stat)->type == tRegular) {
                auto hash = find(shown_, at);
                if (hash && !contents_->holds(*hash) && seen.insert(*hash).second)
                    wanted.push_back({at.abs(), *hash, (*stat)->fileSize.value_or(0)});
            } else if ((*stat)->type == tDirectory) {
                if (auto entries = find(directories_, at))
                    for (auto & [name, _] : *entries)
                        if (filter((at / name).abs()))
                            walk(at / name);
            }
        };
        walk(path);
        for (size_t first = 0; first < wanted.size();) {
            std::vector<std::string> paths;
            uint64_t bytes = 0;
            size_t end = first;
            for (; end < wanted.size() && (paths.empty() || bytes + wanted[end].size <= batchBytes); ++end) {
                paths.push_back(wanted[end].path);
                bytes += wanted[end].size;
            }
            auto contents = tree->read_files(paths);
            if (contents.size() != paths.size())
                throw nix::Error(
                    "the tree at '%s' answered %d files of the %d asked", path_.to_string(), contents.size(), paths.size());
            for (size_t i = 0; i < paths.size(); ++i) {
                auto & want = wanted[first + i];
                auto hash = contents_->keep(std::move(contents[i]));
                if (hash != want.hash)
                    throw changed(want.path, want.hash, hash);
            }
            first = end;
        }
    }

    nix::Error changed(const std::string & path, const std::string & shown, const std::string & hash) const
    {
        return nix::Error(
            "'%s' in '%s' changed after its tree was shown: its hash was %s, its bytes hash to %s",
            path,
            path_.to_string(),
            shown,
            hash);
    }

    /**
     * Read `path` through the tree once, however many evaluator threads
     * miss it at the same time: the others wait for that read's bytes,
     * or its failure. Each would be one more round trip to a remote
     * client. A failure is not kept, so a later read tries again.
     */
    std::string readOnce(const nix::CanonPath & path, const std::optional<std::string> & shown)
    {
        std::promise<std::string> reading;
        std::shared_future<std::string> pending;
        {
            std::lock_guard lock(mutex_);
            if (auto i = inFlight_.find(path.abs()); i != inFlight_.end())
                pending = i->second;
            else
                inFlight_.emplace(path.abs(), reading.get_future().share());
        }
        if (pending.valid())
            return pending.get();
        try {
            nix::StringSink collected;
            target()->readFile(path, collected, [](uint64_t) {});
            auto hash = contents_->keep(collected.s);
            if (shown && hash != *shown)
                throw changed(path.abs(), *shown, hash);
            {
                std::lock_guard lock(mutex_);
                hashes_.insert_or_assign(path.abs(), hash);
                inFlight_.erase(path.abs());
            }
            reading.set_value(collected.s);
            return std::move(collected.s);
        } catch (...) {
            {
                std::lock_guard lock(mutex_);
                inFlight_.erase(path.abs());
            }
            reading.set_exception(std::current_exception());
            throw;
        }
    }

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

    /** Under the lock: learn the shape once every chunk is held. */
    void learnShape()
    {
        if (complete_ || chunks_.empty())
            return;
        for (auto & hash : chunks_)
            if (!held_.contains(hash))
                return;
        for (auto & hash : chunks_)
            for (auto & entry : readChunk(held_.at(hash)))
                learnEntry(entry);
        held_.clear();
        complete_ = true;
    }

    void learnEntry(const ShapeEntry & entry)
    {
        stats_.insert_or_assign(
            entry.path, Stat{.type = entry.type, .fileSize = entry.size, .isExecutable = entry.executable});
        if (entry.path != "/") {
            nix::CanonPath at{entry.path};
            directories_[at.parent()->abs()].insert_or_assign(entry_name(*at.baseName()), entry.type);
        }
        switch (entry.type) {
        case tDirectory:
            directories_.try_emplace(entry.path);
            break;
        case tRegular:
            shown_.insert_or_assign(entry.path, entry.hash);
            shownHashes_.insert(entry.hash);
            break;
        case tSymlink:
            links_.insert_or_assign(entry.path, entry.target);
            break;
        default:
            break;
        }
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
    std::map<std::string, std::shared_future<std::string>> inFlight_;
    std::shared_ptr<FileContents> contents_;
    // The shape's chunk hashes, in order, and the chunks taken until the
    // last one is in.
    std::vector<std::string> chunks_;
    std::map<std::string, std::string> held_;
    bool complete_ = false;
};

} // namespace huggorm
