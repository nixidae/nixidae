#pragma once
/**
 * File contents an EvalState's mounts have read, keyed by their SHA-256
 * (nixidae/nixidae#738, nixidae/nixidae#1710).
 *
 * Every mount on one state keeps its file bytes here. A tree after an
 * edit mounts at a new store path, but most of its files are the ones
 * the last tree had; a client that sends each file's hash with the mount
 * gets those from here instead of over the link.
 *
 * The key is the hash this side computes of the bytes it received, never
 * one a client claims, so a lookup answers only bytes that really have
 * that hash. Bytes read back from disk are hashed again for the same
 * reason: a truncated or altered file answers nothing.
 *
 * Two modes:
 *
 * - In memory, the default: one store per state. Past `memoryBudget`
 *   bytes, new contents are not kept; nothing is evicted.
 * - On disk, in a directory: the server gives one to every state a
 *   principal (one SSH key, or the server's own user) creates, so a new
 *   state starts with what that principal's earlier states read. Never
 *   one process-wide: knowing another principal's file hash would be
 *   enough to read that file. A state that is shared or claimed keeps
 *   its creator's store, so a share also grants lookups in it.
 *
 * On disk, the least recently used files go once `budget` is passed.
 * The accounting is per process: servers that share a directory (one
 * per stdio connection) each see what the others wrote when they first
 * use it, and each evicts from what it knows. A file another process
 * removed answers nothing, and the mount then reads it from its client.
 *
 * The constructor does no I/O. The directory is made and read at first
 * use, on the evaluator's thread. A write that fails keeps nothing and
 * warns once; it never fails an evaluation.
 */

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <map>
#include <mutex>
#include <optional>
#include <random>
#include <sstream>
#include <string>
#include <system_error>
#include <utility>
#include <vector>

#include "nix/util/hash.hh"
#include "nix/util/logging.hh"

namespace huggorm {

class FileContents
{
public:
    static constexpr size_t memoryBudget = 256 << 20;

    FileContents() = default;

    FileContents(std::filesystem::path directory, std::uint64_t budget)
        : directory_(std::move(directory))
        , budget_(budget)
    {
    }

    static std::string hashOf(std::string_view data)
    {
        return nix::hashString(nix::HashAlgorithm::SHA256, data).to_string(nix::HashFormat::Base16, false);
    }

    std::optional<std::string> find(const std::string & hash) const
    {
        if (!directory_) {
            std::lock_guard lock(mutex_);
            auto i = contents_.find(hash);
            if (i == contents_.end())
                return std::nullopt;
            return i->second;
        }
        {
            std::lock_guard lock(mutex_);
            load();
            if (!index_.contains(hash))
                return std::nullopt;
        }
        auto file = *directory_ / hash;
        auto data = readAll(file);
        std::lock_guard lock(mutex_);
        if (!data || hashOf(*data) != hash) {
            if (auto i = index_.find(hash); i != index_.end()) {
                bytes_ -= i->second.size;
                index_.erase(i);
            }
            if (data) {
                std::error_code ignored;
                std::filesystem::remove(file, ignored);
            }
            return std::nullopt;
        }
        if (auto i = index_.find(hash); i != index_.end())
            i->second.used = now();
        // The mtime is the use other processes see at their first read.
        std::error_code ignored;
        std::filesystem::last_write_time(file, std::filesystem::file_time_type::clock::now(), ignored);
        return data;
    }

    bool holds(const std::string & hash) const
    {
        std::lock_guard lock(mutex_);
        if (!directory_)
            return contents_.contains(hash);
        load();
        return index_.contains(hash);
    }

    /** Keep `data`, and answer the hash it is kept under. */
    std::string keep(std::string data)
    {
        auto hash = hashOf(data);
        if (!directory_) {
            std::lock_guard lock(mutex_);
            if (bytes_ + data.size() <= memoryBudget) {
                auto size = data.size();
                if (contents_.emplace(hash, std::move(data)).second)
                    bytes_ += size;
            }
            return hash;
        }
        {
            std::lock_guard lock(mutex_);
            load();
            if (!usable_ || data.size() > budget_ || index_.contains(hash))
                return hash;
        }
        if (!write(*directory_, hash, data))
            return hash;
        std::vector<std::filesystem::path> victims;
        {
            std::lock_guard lock(mutex_);
            if (index_.emplace(hash, Entry{data.size(), now()}).second)
                bytes_ += data.size();
            victims = evict();
        }
        for (auto & victim : victims) {
            std::error_code ignored;
            std::filesystem::remove(victim, ignored);
        }
        return hash;
    }

    /**
     * Names say which contents a key stands for, which a hash cannot:
     * a tree's fingerprint names its shape's chunks. A name holds a small
     * value, not counted in the budget. On disk the newest `maxNames`
     * stay, in `names/`, one file per key's SHA-256.
     */
    static constexpr size_t maxNames = 256;

    std::optional<std::string> named(const std::string & key) const
    {
        if (!directory_) {
            std::lock_guard lock(mutex_);
            auto i = names_.find(key);
            if (i == names_.end())
                return std::nullopt;
            return i->second;
        }
        return readAll(*directory_ / "names" / hashOf(key));
    }

    void name(const std::string & key, const std::string & value)
    {
        if (!directory_) {
            std::lock_guard lock(mutex_);
            names_.insert_or_assign(key, value);
            return;
        }
        {
            std::lock_guard lock(mutex_);
            load();
            if (!usable_)
                return;
        }
        auto names = *directory_ / "names";
        std::error_code error;
        std::filesystem::create_directory(names, error);
        if (error) {
            failed("cannot make names in", *directory_, error);
            return;
        }
        if (!write(names, hashOf(key), value))
            return;
        std::vector<std::pair<std::filesystem::file_time_type, std::filesystem::path>> held;
        for (auto & entry : std::filesystem::directory_iterator(names, error)) {
            std::error_code ignored;
            if (isHash(entry.path().filename().string()))
                held.emplace_back(entry.last_write_time(ignored), entry.path());
        }
        if (held.size() <= maxNames)
            return;
        std::ranges::sort(held);
        for (size_t i = 0; i < held.size() - maxNames; ++i) {
            std::error_code ignored;
            std::filesystem::remove(held[i].second, ignored);
        }
    }

private:
    struct Entry
    {
        std::uint64_t size;
        std::int64_t used;
    };

    static std::int64_t now()
    {
        return std::chrono::duration_cast<std::chrono::nanoseconds>(
                   std::filesystem::file_time_type::clock::now().time_since_epoch())
            .count();
    }

    static std::optional<std::string> readAll(const std::filesystem::path & file)
    {
        std::ifstream in(file, std::ios::binary);
        if (!in)
            return std::nullopt;
        std::ostringstream out;
        out << in.rdbuf();
        if (in.bad())
            return std::nullopt;
        return std::move(out).str();
    }

    static bool isHash(const std::string & name)
    {
        return name.size() == 64 && std::ranges::all_of(name, [](char c) {
                   return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
               });
    }

    /** Make the directory and read what it holds, once. Under the lock. */
    void load() const
    {
        if (loaded_)
            return;
        loaded_ = true;
        std::error_code error;
        std::filesystem::create_directories(*directory_, error);
        if (!error)
            std::filesystem::permissions(*directory_, std::filesystem::perms::owner_all,
                                         std::filesystem::perm_options::replace, error);
        if (error) {
            failed("cannot make", *directory_, error);
            return;
        }
        for (auto & entry : std::filesystem::directory_iterator(*directory_, error)) {
            auto name = entry.path().filename().string();
            std::error_code ignored;
            if (name.starts_with(".tmp-")) {
                // A writer that died between write and rename.
                std::filesystem::remove(entry.path(), ignored);
                continue;
            }
            if (!isHash(name) || !entry.is_regular_file(ignored))
                continue;
            auto size = entry.file_size(ignored);
            auto used = entry.last_write_time(ignored).time_since_epoch();
            index_.emplace(name, Entry{size, std::chrono::duration_cast<std::chrono::nanoseconds>(used).count()});
            bytes_ += size;
        }
        if (error) {
            failed("cannot read", *directory_, error);
            index_.clear();
            bytes_ = 0;
            return;
        }
        usable_ = true;
    }

    bool write(const std::filesystem::path & directory, const std::string & name, const std::string & data)
    {
        thread_local std::mt19937_64 random{std::random_device{}()};
        auto temporary = directory / (".tmp-" + std::to_string(random()));
        std::error_code error;
        {
            std::ofstream out(temporary, std::ios::binary | std::ios::trunc);
            if (out) {
                std::filesystem::permissions(temporary, std::filesystem::perms::owner_read
                                                             | std::filesystem::perms::owner_write,
                                             std::filesystem::perm_options::replace, error);
                out.write(data.data(), static_cast<std::streamsize>(data.size()));
                out.close();
            }
            if (!out && !error)
                error = std::make_error_code(std::errc::io_error);
        }
        if (!error)
            std::filesystem::rename(temporary, directory / name, error);
        if (error) {
            std::error_code ignored;
            std::filesystem::remove(temporary, ignored);
            failed("cannot write to", *directory_, error);
            return false;
        }
        return true;
    }

    /** The files to remove so that what is kept fits the budget. Under the lock. */
    std::vector<std::filesystem::path> evict()
    {
        std::vector<std::filesystem::path> victims;
        if (bytes_ <= budget_)
            return victims;
        std::vector<std::pair<std::int64_t, std::string>> order;
        order.reserve(index_.size());
        for (auto & [hash, entry] : index_)
            order.emplace_back(entry.used, hash);
        std::ranges::sort(order);
        // Down to nine tenths, so the next few writes do not each sort the index.
        auto target = budget_ - budget_ / 10;
        for (auto & [used, hash] : order) {
            if (bytes_ <= target)
                break;
            auto i = index_.find(hash);
            bytes_ -= i->second.size;
            index_.erase(i);
            victims.push_back(*directory_ / hash);
        }
        return victims;
    }

    void failed(const char * what, const std::filesystem::path & directory, const std::error_code & error) const
    {
        if (!warned_.exchange(true))
            nix::warn("huggorm %s the file store '%s': %s; file contents are not kept there", what,
                      directory.string(), error.message());
    }

    mutable std::mutex mutex_;
    // In memory.
    std::map<std::string, std::string> contents_;
    std::map<std::string, std::string> names_;
    // On disk.
    std::optional<std::filesystem::path> directory_;
    std::uint64_t budget_ = 0;
    mutable bool loaded_ = false;
    mutable bool usable_ = false;
    mutable std::map<std::string, Entry> index_;
    mutable std::atomic<bool> warned_ = false;
    // Both modes.
    mutable std::uint64_t bytes_ = 0;
};

} // namespace huggorm
