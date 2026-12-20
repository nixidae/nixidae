#pragma once

/**
 * The C++ a declaration could not have written, for the evaluator.
 *
 * Two classes, and each exists for a reason libexpr forces on us.
 *
 * `Evaluator` owns what a `nix::EvalState` needs and does not own.
 * Upstream says both settings objects "must outlive the lifetime of
 * this EvalState", and the store is a `ref<Store>` the state keeps a
 * share of. One owner holds all four, so the order is stated once
 * here rather than depended on from three places.
 *
 * `Bridge` is a ROOT. A `nix::Value` lives in the collector's heap
 * and belongs to nobody: it stays alive for exactly as long as the
 * collector can SEE a pointer to it, and the collector scans
 * registered thread stacks and its own heap - not Python's. A Python
 * object holding a bare `Value *` roots nothing.
 *
 * The root is upstream's. `nix::allocRootValue` returns a
 * `std::shared_ptr<Value *>` allocated from a traceable allocator
 * (value.hh:1444, eval.cc:105), which is the same trick a hand-rolled
 * `GC_malloc_uncollectable` cell used to do here. Ours is gone: a
 * hand root beside an upstream root is one fact declared twice.
 * Determinate Nix's `RootValue` is a move-only slot, and `Root` below
 * shares one, so a Bridge copies either the same way.
 *
 * EVERY Bridge takes its OWN root. A child never borrows its
 * parent's. The two lifetimes are different mechanisms - the server's
 * `parents=[self]` keeps the STATE leased, and the root keeps the
 * VALUE reachable - so a client that drops a parent handle and keeps
 * a child needs both, and only one of them is the lease.
 *
 * A Bridge also carries its Evaluator, which is not bookkeeping. A
 * `nix::Value` is not self-describing: an attribute name is a
 * `Symbol`, a `uint32_t` index into the producing state's
 * `SymbolTable`, so rendering one needs the state in hand. The mock's
 * value carried its own strings and hid this.
 */

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <map>
#include <memory>
#include <optional>
#include <sstream>
#include <set>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

// `eval.hh` only forward-declares the concurrent map its caches are.
#include <boost/unordered/concurrent_flat_map.hpp>

// A LINE CROSSED, and worth naming. Everything else in this header is
// C++ over nix, and nanobind appears only in the emitted modules that
// include it. `register_primop` cannot be: a primop implemented in
// Python is a C++ callback that re-enters the interpreter, so the
// callable and the GIL are part of the fact this header carries.
//
// It is the ONLY thing here that needs it, and it stays that way -
// anything else reaching for nanobind is a mapping in a costume.
#include <nanobind/nanobind.h>

namespace nb = nanobind;

#include "nix/expr/attr-set.hh"
#include "nix/expr/eval-settings.hh"
#include "nix/expr/eval.hh"
#include "nix/expr/nixexpr.hh"
#include "nix/expr/symbol-table.hh"
#include "nix/expr/value.hh"
#include "nix/fetchers/fetch-settings.hh"
#include "nix/flake/flake.hh"
#include "nix/store/globals.hh"
#include "nix/store/store-api.hh"
#include "nix/store/store-open.hh"

// Determinate Nix's `RootValue` is a move-only handle from a slot pool;
// upstream's is `allocRootValue`'s `shared_ptr<Value *>`.
#if __has_include("nix/expr/root-value.hh")
#include "nix/expr/root-value.hh"
#endif

// The log tap and the collector, each in a file of its own. Carl:
// "there's no point in limiting the amount of files, separate as
// appropriate."
//
// Neither depends on the other and neither depends on the evaluator,
// which is what made them the two to move first. This file depends on
// the collector - `alloc` and every Bridge register a thread - so
// `gc.hpp` is included rather than merely adjacent.
//
// ABOVE the namespace, and that is not style. Included inside it they
// nest, and every name in them becomes `huggorm::huggorm::` - which
// is what the compiler said when they were first put where the code
// used to be.
#include "huggorm_decl/cpp/error_info.hpp"
#include "huggorm_decl/cpp/file_contents.hpp"
#include "huggorm_decl/cpp/gc.hpp"
#include "huggorm_decl/cpp/fiber_stack.hpp"
#include "huggorm_decl/cpp/logging.hpp"
#include "huggorm_decl/cpp/settings.hpp"

namespace huggorm {

/**
 * Which arm a value holds, and `nThunk` for one not yet initialised.
 *
 * Upstream spells that `type<true>()`; its plain `type()` is undefined
 * on an uninitialised value, and a builder holds one. Determinate
 * Nix's `type()` takes no argument and answers `nThunk` there itself.
 * A template, so the spelling this Nix lacks is never looked up.
 */
template <typename V>
nix::ValueType value_type(const V & v)
{
    if constexpr (requires { v.template type<true>(); })
        return v.template type<true>();
    else
        return v.type();
}

/**
 * Waits until `state` has written `drv_path`, as Nix does before it
 * builds (`installable-attr-path.cc`): a build reads each `.drv` from the
 * eval store. `settled` waits only after the call, too late for a build
 * inside it (nixidae/nixidae#1966). Upstream writes in place.
 */
template <typename S, typename P>
void wait_for_path(S & state, const P & drv_path)
{
    if constexpr (requires { state.waitForPath(drv_path); })
        state.waitForPath(drv_path);
}

/**
 * Runs `body`, then waits for the store writes the state has queued,
 * and answers what `body` answered.
 *
 * Determinate Nix writes a derivation from a worker thread, so its path
 * is not valid when the evaluation returns. Its own C API waits after
 * every call (`nix_api_expr.cc`), and the emitted binding of every
 * method on a state's objects calls this. A failed write raises here.
 * Upstream writes in place, and has nothing to wait for.
 *
 * `Evaluates`: the call can evaluate, so it marks the state as having
 * evaluated before `body` runs. The emitter sets it for a call that
 * releases the GIL; an `@instant` call does not evaluate.
 *
 * Only a call that evaluates waits: a read cannot queue a write. The
 * wait locks the writer's state even when nothing is queued
 * (`async-path-writer.cc:161`), so eight threads reading one state
 * spent 17 % of their cycles on that lock (nixidae/nixidae#1557).
 *
 * Only the outermost call on a state, per thread, waits. A Python
 * primop runs inside an evaluation, and a call it makes waited for the
 * write that call queued, so every derivation a primop made was written
 * before the evaluation went on: 10.9 ms per derivation against 0.36 ms
 * for Nix's own `derivation`. The outer call waits for all of them when
 * it ends. So inside a primop, a `.drv` written by a call that primop
 * made may not be in the store yet, as for Nix's own primops. A call on
 * another state inside that primop is outermost for its own state, and
 * waits: the outer call waits only for its own state's writes.
 */
struct Settling
{
    const void * state;
    const Settling * outer;
};

inline thread_local const Settling * settling = nullptr;

template <bool Evaluates = false, typename Self, typename Body>
std::invoke_result_t<Body> settled(Self & self, Body && body)
{
    static_assert(requires { self.state(); }, "an affine class reaches its state with state()");
    if constexpr (Evaluates)
        self.eval_core().mark_evaluated();
    if constexpr (Evaluates && requires { self.state().waitForAllPaths(); }) {
        struct Inside
        {
            Settling frame;
            explicit Inside(const void * state)
                : frame{state, settling}
            {
                settling = &frame;
            }
            ~Inside() { settling = frame.outer; }
        };
        const void * const state = &self.state();
        bool outermost = true;
        for (const Settling * f = settling; f; f = f->outer)
            if (f->state == state)
                outermost = false;
        Inside inside{state};
        if constexpr (std::is_void_v<std::invoke_result_t<Body>>) {
            body();
            if (outermost)
                self.state().waitForAllPaths();
        } else {
            std::invoke_result_t<Body> answer = body();
            if (outermost)
                self.state().waitForAllPaths();
            return answer;
        }
    } else {
        return body();
    }
}

/**
 * A copyable root over one value: copies share one root, as a
 * `shared_ptr` does. `*root` is the rooted `Value *`.
 */
#if __has_include("nix/expr/root-value.hh")
using Root = std::shared_ptr<const nix::RootValue>;

inline Root make_root(nix::Value * v)
{
    return std::make_shared<const nix::RootValue>(v);
}

inline nix::Value * rooted(const Root & root)
{
    return **root;
}
#else
using Root = nix::RootValue;

inline Root make_root(nix::Value * v)
{
    return nix::allocRootValue(v);
}

inline nix::Value * rooted(const Root & root)
{
    return *root;
}
#endif

// `Evaluator::wrap` answers one and is declared before `Bridge` is
// defined, so the name has to exist first. It sat in `gc.hpp` after
// the split, where nothing used it.
class Bridge;
class Evaluator;
struct Repl;

// ---- the file cache, which libexpr keeps to itself ----------------
//
// nixidae/nixidae#553 wants the server to watch every file an evaluation
// read, so a change can invalidate the warm state rather than throw
// it away. libexpr KNOWS - `EvalState::fileEvalCache` is keyed by
// resolved path - and offers no way to ask: the member is private
// (`eval.hh:481`), and the accessor every read goes through is a
// `const ref<SourceAccessor>` the constructor builds from the
// settings alone (`eval.cc:267`), so there is nothing to substitute
// on the way in either.
//
// So the cache is reached the one way the standard allows without a
// patch. [temp.spec]/6: access checking is NOT performed on the names
// used in an explicit instantiation, so a template taking the member
// pointer as a non-type parameter may be instantiated with a private
// one, and the friend it defines hands it out afterwards. Legal,
// portable, and the reason Carl chose it over patching nixpkgs.
//
// A HELPER, not a mapping. It is the same shape as the GC root above:
// infrastructure over a foreign library that exposes no API for the
// fact, which generated code then CALLS. `cached_files` is what the
// declaration's `Cxx` body says, and the emitter writes the binding.
//
// It fails LOUDLY if upstream renames or removes the member: the
// explicit instantiation stops compiling. That is the right failure
// for a reach into a private, and better than a silent empty answer.

template <typename Tag, auto Member>
struct Reach
{
    friend auto get(Tag) { return Member; }
};

struct FileEvalCache
{
};
auto get(FileEvalCache);

template struct Reach<FileEvalCache, &nix::EvalState::fileEvalCache>;

struct ImportResolutionCache
{
};
auto get(ImportResolutionCache);

template struct Reach<ImportResolutionCache, &nix::EvalState::importResolutionCache>;

// Nix keeps what `"${./x}"` copied to the store in a `srcToStore` map, so
// an edited file still interpolates to its old copy (nixidae/nixidae#940).
// 2.34 holds it on `EvalState`; 2.35 moved it to `fetchers::Settings`,
// where huggorm's patch `nix-forget-src-to-store` erases one path
// (nixidae/nixidae#997). `fetch-tree.hh` tells them apart, as 2.34
// lacks it.
#if !__has_include("nix/expr/fetch-tree.hh")
#define HUGGORM_SRC_TO_STORE 1
struct SrcToStore
{
};
auto get(SrcToStore);

template struct Reach<SrcToStore, &nix::EvalState::srcToStore>;
#endif

// `EvalState::addPrimOp` is private too (`eval.hh:837`), so the same
// rule reaches it. A member FUNCTION this time rather than a data
// member, which `auto Member` already covers - the shim needed no
// change to take one.
struct AddPrimOp
{
};
auto get(AddPrimOp);

template struct Reach<AddPrimOp, &nix::EvalState::addPrimOp>;

/**
 * Every file whose evaluation this state has cached, resolved.
 *
 * The set a filesystem change would invalidate. `import` goes through
 * `evalFile` (primops.cc:312), so a file reached from inside an
 * expression is here as surely as the one the caller named - which is
 * the whole reason this reads libexpr's cache rather than counting
 * what our own binding was asked to evaluate.
 *
 * Resolved, so `/foo` is here as `/foo/default.nix`: that is what the
 * cache is keyed by and what a watch has to name.
 */
inline std::vector<std::string> cached_files(const nix::EvalState & state)
{
    std::vector<std::string> out;
    (state.*get(FileEvalCache{}))->cvisit_all([&](const auto & entry) {
        out.push_back(entry.first.to_string());
    });
    return out;
}

/**
 * Forgets one file, so the next evaluation of it reads the disk.
 *
 * `resetFileCache()` is the only public way to do this, and it is not
 * a coarser version of the same thing: it also clears `inputCache`,
 * so one edited local file costs a re-fetch of every flake input over
 * the network. A state meant to live for days cannot pay that.
 *
 * TWO keys, because the caches are keyed differently. `fileEvalCache`
 * is keyed by the RESOLVED path, so forgetting `/foo` has to erase
 * `/foo/default.nix` - erasing only what the caller said would leave
 * the value cached, and the next evaluation would re-resolve, hit it,
 * and answer STALE. The resolution itself goes too: a symlink that
 * retargets, or a `/foo` that gains or loses a `default.nix`, changes
 * what `/foo` resolves TO, and re-resolving costs one stat.
 *
 * Collect first, erase after. `cvisit_all` holds a lock over the map
 * for the length of the visit, so an erase from inside the visitor is
 * a deadlock on that same map.
 *
 * Safe because an `EvalState` is AFFINE in this repo - one thread per
 * state at a time. That is huggorm's policy, not libexpr's guarantee:
 * the map itself tolerates concurrent writers, but nothing here
 * defends the read-then-erase against a racing evaluation refilling
 * the entry in between.
 *
 * A path that was never a key erases nothing, which is what makes a
 * caller free to feed a whole closure in without filtering it.
 */
inline void forget_file(nix::EvalState & state, const nix::SourcePath & given)
{
    std::vector<nix::SourcePath> evaluated{given};
    std::vector<nix::SourcePath> resolutions;

    (state.*get(ImportResolutionCache{}))->cvisit_all([&](const auto & entry) {
        if (entry.first == given)
            evaluated.push_back(entry.second);
        if (entry.first == given || entry.second == given)
            resolutions.push_back(entry.first);
    });

    for (const auto & key : evaluated)
        (state.*get(FileEvalCache{}))->erase(key);
    for (const auto & key : resolutions)
        (state.*get(ImportResolutionCache{}))->erase(key);
#ifdef HUGGORM_SRC_TO_STORE
    (state.*get(SrcToStore{}))->erase(given);
#else
    state.fetchSettings.forgetSrcToStore(given);
#endif
}

// ---- one evaluator, and everything it outlives --------------------

/**
 * Everything a `nix::EvalState` needs and does not own, on the heap
 * and shared.
 *
 * The Python object and every Bridge hold a share, so the state dies
 * with whichever of them goes last - which is producer pinning as a
 * C++ fact rather than a rule somebody has to keep.
 *
 * It is a separate object rather than `enable_shared_from_this` on
 * the bound class. nanobind does not construct a bound instance
 * through `std::make_shared`, so the weak reference that
 * `shared_from_this` needs is never armed and the first call throws
 * `bad_weak_ptr` - verified, not guessed.
 *
 * Member order IS construction order, and it is not arbitrary:
 * `EvalState` takes both settings objects by reference, so each has
 * to already exist. One class is what makes that a compile-time fact rather
 * than a comment.
 */
class EvalCore
{
public:
    EvalCore(nix::ref<nix::Store> store, const Settings & settings,
             std::shared_ptr<nix::Store> build_store, std::shared_ptr<FileContents> contents)
        // The process's `readOnlyMode`, as `common-eval-args.cc:25` wires
        // it: `derivationStrict` reads that global and not this object.
        : eval_settings_(nix::settings.readOnlyMode)
        , configured_(apply_configured(fetch_settings_, eval_settings_, settings))
        , store_(std::move(store))
        , build_store_(std::move(build_store))
        , state_(nix::LookupPath{}, store_, fetch_settings_, eval_settings_, build_store_)
        , file_contents_(contents ? std::move(contents) : std::make_shared<FileContents>())
    {
    }

    EvalCore(const EvalCore &) = delete;
    EvalCore & operator=(const EvalCore &) = delete;

    nix::EvalState & state() { return state_; }

    nix::Store & store() const { return *store_; }

    // The state holds both by const reference and reads most names at
    // the point of use, so a write here reaches the next evaluation.
    nix::EvalSettings & eval_settings() { return eval_settings_; }
    nix::fetchers::Settings & fetch_settings() { return fetch_settings_; }

    // What this state's mounts have read, shared by all of them.
    const std::shared_ptr<FileContents> & file_contents() const { return file_contents_; }

    // -- the ONE strong reference to each registered callable ------
    //
    // A primop's `impl` used to capture the `nb::object` itself, and
    // that made an UNCOLLECTABLE cycle: the callable is normally a
    // closure over the state that registered it - `state.make_int` is
    // how a primop builds its result - so the state reached the
    // callable through nix's base env, and the callable reached the
    // state through its closure cell. Python's collector cannot walk
    // the first arm, which lives in C++ memory it knows nothing
    // about. Measured in nixidae/nixidae#630: two `gc.collect()` calls did
    // not free it.
    //
    // So the reference lives HERE, in one place a `tp_traverse` slot
    // can report and a `tp_clear` slot can drop, and the lambda
    // carries an INDEX instead. The `weak_ptr` it already held is
    // what it looks the index up through.
    //
    // `release` empties each slot rather than the vector, because an
    // index handed to a lambda has to stay valid: a cleared slot is
    // an empty `nb::object` the lambda refuses on, and a shorter
    // vector would be an out-of-range read.
    //
    // It is written on the state's affine thread and READ on an
    // evaluation thread and by `tp_traverse` on whichever thread runs a
    // collection, so a `push_back` racing a read reallocates under it.
    //
    // Every reader and writer is attached to Python (holds the GIL on a
    // GIL build):
    //
    //   hold_primop     the emitted `register_primop` binding takes
    //                   NO `nb::call_guard<nb::gil_scoped_release>`,
    //                   unlike `subscribe_logs` beside it - checked
    //                   in the emitted `eval.cpp`, not assumed
    //   primop          the lambda reads after `gil_scoped_acquire`
    //   tp_traverse     the collector runs it
    //   release_primops `tp_clear`, likewise
    //   ~EvalCore       acquires it, and is the last owner anyway
    //
    // On a GIL build that is the whole invariant, and `primops_mutex_`
    // compiles to nothing. On a free-threaded build two attached
    // threads run at once, so `hold_primop` and `primop` take the mutex.
    // `tp_traverse` and `tp_clear` do NOT: the free-threaded collector
    // stops every other thread first, and a thread stopped while waiting
    // on a PyMutex has detached, so it holds nothing. A lock there could
    // only wait on a stopped thread.
    //
    // So giving `register_primop` a release guard - which `blocking`
    // decides - would be a data race, not a speed-up. Registration is
    // a vector push and a map insert; there is nothing to release for.

    std::size_t hold_primop(nb::object fn)
    {
        nb::ft_lock_guard held(primops_mutex_);
        primops_.push_back(std::move(fn));
        return primops_.size() - 1;
    }

    /** The callable at `slot`, or an empty object once cleared. */
    nb::object primop(std::size_t slot) const
    {
        nb::ft_lock_guard held(primops_mutex_);
        return slot < primops_.size() ? primops_[slot] : nb::object();
    }

    const std::vector<nb::object> & primops() const { return primops_; }

    void release_primops()
    {
        for (auto & fn : primops_)
            fn.reset();
    }

    /** The `Evaluator` over this core while it lives. An atomic: a Value
     * made on any thread reads it, and without a GIL nothing orders that
     * read against the `Evaluator`'s constructor and destructor. */
    const Evaluator * owner() const { return owner_.load(std::memory_order_acquire); }
    void set_owner(const Evaluator * owner) { owner_.store(owner, std::memory_order_release); }

    /**
     * Whether a call on this state's objects could have evaluated. After
     * one, `register_primop` refuses: `addPrimOp` writes and re-sorts
     * `builtins` in place, and Determinate Nix's evaluator threads read
     * it, with work that `builtins.parallel` started and that outlives
     * the call. TSAN: `attr-set.hh:346` against `:357`, with a GIL and
     * without. Nix's C API registers a primop only for states made
     * after the call.
     */
    bool evaluated() const { return evaluated_.load(std::memory_order_relaxed); }
    void mark_evaluated() const { evaluated_.store(true, std::memory_order_relaxed); }

    /**
     * Drops the callables with the GIL HELD, before anything else.
     *
     * An `nb::object` going out of scope decrements a Python
     * refcount, and this destructor runs wherever the last share of
     * the core is dropped - `make_core`'s deleter exists because that
     * can be a pool worker, the server's reaper or a Python
     * finalizer. Only the last of those holds the GIL.
     *
     * A destructor BODY runs before any member is destroyed, so this
     * also removes the member-order question: the vector is empty by
     * the time its own destructor runs, whatever position it holds.
     *
     * `gil_scoped_acquire` is re-entrant, so the common case - a
     * Python finalizer that already holds it - costs a counter.
     */
    ~EvalCore()
    {
        if (primops_.empty())
            return;
        nb::gil_scoped_acquire gil;
        primops_.clear();
    }

    // How many cores exist in this process: a closed session that leaves
    // one behind keeps its evaluation's roots (nixidae/nixidae#1624).
    static std::int64_t live() { return Live::count.load(std::memory_order_relaxed); }

private:
    // Before every other member, so it counts down only once the state
    // and everything after it are gone.
    struct Live
    {
        static inline std::atomic<std::int64_t> count = 0;
        Live() { count.fetch_add(1, std::memory_order_relaxed); }
        ~Live() { count.fetch_sub(1, std::memory_order_relaxed); }
        Live(const Live &) = delete;
        Live & operator=(const Live &) = delete;
    } live_;
    // Before the settings, because `nix::EvalState` asserts the collector is up, and
    // `nix::initGC` sets `nix-path` before the settings below copy it.
    struct GcStarted
    {
        GcStarted() { gc_start(); }
    } gc_started_;
    nix::fetchers::Settings fetch_settings_;
    nix::EvalSettings eval_settings_;
    // Between the settings and the state: nix.conf has to reach the
    // settings before `state_` reads them.
    bool configured_;
    nix::ref<nix::Store> store_;
    // Null when the state builds where it evaluates, which is what
    // `EvalState` itself takes a null to mean.
    std::shared_ptr<nix::Store> build_store_;
    nix::EvalState state_;
    std::vector<nb::object> primops_;
    mutable nb::ft_mutex primops_mutex_;
    std::atomic<const Evaluator *> owner_ = nullptr;
    mutable std::atomic<bool> evaluated_ = false;
    std::shared_ptr<FileContents> file_contents_;
};

/**
 * A core whose DELETER registers the calling thread.
 *
 * `~EvalState` tears down GC-resident structures, and the last share
 * can be dropped by any holder on any thread: an event loop, a pool
 * worker, the server's reaper, a Python finalizer. Putting the
 * registration in the deleter covers every holder that exists and
 * every one that has not been written yet, once, instead of asking
 * each new class to remember.
 *
 * `~Bridge` still registers for itself. Its RootValue deallocates
 * during MEMBER destruction whether or not it holds the last share of
 * the core, so the deleter would not always run for it.
 */
inline std::shared_ptr<EvalCore> make_core(nix::ref<nix::Store> store, const Settings & settings,
                                           std::shared_ptr<nix::Store> build_store,
                                           std::shared_ptr<FileContents> contents)
{
    return {new EvalCore(std::move(store), settings, std::move(build_store), std::move(contents)), [](EvalCore * core) {
                gc_register_thread();
                delete core;
            }};
}

/**
 * A locked flake, and a share of the state that locked it.
 *
 * The share is what a `Bridge` holds, for the same two reasons: the
 * state outlives every object made for it, and the async layer tells a
 * foreign one apart by it. Member order is destruction order in
 * reverse, so the flake goes before the last share of the state.
 */
struct LockedFlake
{
    std::shared_ptr<EvalCore> core;
    nix::flake::LockedFlake locked;

    nix::EvalState & state() const;
    const EvalCore & eval_core() const { return *core; }
};

class Evaluator
{
public:
    // Shares the caller's store rather than opening a second one: an
    // in-memory store opened twice is two empty stores.
    explicit Evaluator(const std::shared_ptr<nix::Store> & store, const std::optional<Settings> & settings = std::nullopt,
                       const std::optional<std::shared_ptr<nix::Store>> & build_store = std::nullopt,
                       const std::optional<std::shared_ptr<FileContents>> & contents = std::nullopt)
        : core_(make_core(nix::ref<nix::Store>(store), settings.value_or(Settings{}),
                          build_store.value_or(nullptr), contents.value_or(nullptr)))
    {
        gc_register_thread();
        core_->set_owner(this);
    }

    ~Evaluator()
    {
        if (core_ && core_->owner() == this)
            core_->set_owner(nullptr);
    }

    nix::EvalState & state() const { return core_->state(); }
    const EvalCore & eval_core() const { return *core_; }
    const std::shared_ptr<FileContents> & file_contents() const { return core_->file_contents(); }

    nix::Store & store() const { return core_->store(); }

    nix::EvalSettings & eval_settings() const { return core_->eval_settings(); }
    nix::fetchers::Settings & fetch_settings() const { return core_->fetch_settings(); }

    // -- the two primitives every producer stands on ---------------
    //
    // `alloc` hands back uninitialised GC memory; `wrap` roots it and
    // ties it to this state. Between them goes ONE initialiser, which
    // is the only part that differs per producer and the only part a
    // declaration names.
    //
    // Neither mentions a Python method, and neither dies if a declared
    // method does - which is what makes them helpers rather than
    // bindings in a costume.

    nix::Value * alloc() const
    {
        gc_register_thread();
        return state().allocValue();
    }

    Bridge wrap(nix::Value * v) const;
    Bridge wrap_builder(nix::Value * v) const;

    /** A locked flake, tied to this state as `wrap` ties a value. */
    LockedFlake keep(nix::flake::LockedFlake && locked) const
    {
        return LockedFlake{core_, std::move(locked)};
    }

    /** An empty REPL scope over this state's base environment. */
    Repl repl() const;

    /**
     * Publishes a Python callable as `builtins.<name>`.
     *
     * A MEMBER rather than a free function only because `core_` is
     * private and a `Bridge` needs it. Nothing else about it belongs
     * to the class.
     *
     * The full argument is beside the definition, below `Bridge`.
     */
    void register_primop(const std::string & name, std::size_t arity,
                         nb::object fn) const;

    /** A Python callable as an anonymous function value. */
    Bridge make_primop(const std::string & name, std::size_t arity,
                       nb::object fn) const;

    // What the GC slots below report and drop. On the CORE rather
    // than here, because a Bridge shares the core and the callables
    // have to outlive this wrapper exactly as the state does.
    const std::vector<nb::object> & primops() const
    {
        return core_->primops();
    }

    void release_primops() const { core_->release_primops(); }

private:

    std::shared_ptr<EvalCore> core_;
};

// ---- letting Python's collector see the callables ------------------
//
// A HELPER the EMITTER BINDS TO. The declaration says
// `@gc_slots("huggorm::evaluator_slots")` and the generated
// `nb::class_` names this table; nothing here resolves a Python name,
// and generated code is the only caller.
//
// nanobind offers no abstraction for this - its own `refleaks.rst`
// says so and says to drop to the CPython slots, which is what these
// are. Read there rather than recalled, after nixidae/nixidae#630 measured
// the leak.
//
// A declaration cannot carry it. A traversal is a FUNCTION the
// interpreter calls during collection, over a member the declaration
// does not know exists, and the DSL has no way to say "visit this".

/**
 * Report the callables, so a cycle through them is visible.
 *
 * `Py_VISIT(Py_TYPE(self))` first: an instance depends on its type,
 * and nanobind's own example starts there.
 *
 * The readiness check is not defensive noise. A traversal can run
 * after `__new__` and before the C++ constructor finished, and
 * reading the object then is reading uninitialised memory.
 *
 * A `const &` and no `nb::object` copy, deliberately: nanobind's doc
 * changed its own example for this, because under free-threading a
 * traversal that takes a reference to what it visits is wrong.
 */
inline int evaluator_tp_traverse(PyObject * self, visitproc visit, void * arg)
{
    Py_VISIT(Py_TYPE(self));
    if (!nb::inst_ready(self))
        return 0;
    for (const auto & fn : nb::inst_ptr<Evaluator>(self)->primops())
        Py_VISIT(fn.ptr());
    return 0;
}

/**
 * Break the cycle, by dropping the one reference that closes it.
 *
 * Python calls this only for an object it has already proved
 * unreachable, so releasing the callables cannot strand a caller.
 *
 * NO GATE DRIVES THIS, and it was measured rather than assumed.
 * Disabling this function changes nothing: the suite still passes and
 * nothing leaks. The reason is CPython's rule, which nanobind's own
 * doc states - every type in a cycle needs `tp_traverse`, and only
 * ONE of them needs `tp_clear`. The other participants here are a
 * function object and a cell, and both carry their own.
 *
 * It stays because that is a fact about THIS cycle, not about the
 * class. An `EvalState` reached only through C++ participants would
 * have nothing else to clear. Kept as correctness, and recorded as
 * untested (nixidae/nixidae#630).
 */
inline int evaluator_tp_clear(PyObject * self)
{
    nb::inst_ptr<Evaluator>(self)->release_primops();
    return 0;
}

inline PyType_Slot evaluator_slots[] = {
    {Py_tp_traverse, reinterpret_cast<void *>(evaluator_tp_traverse)},
    {Py_tp_clear, reinterpret_cast<void *>(evaluator_tp_clear)},
    {0, nullptr},
};

/**
 * A reference to the Python `EvalState` over a core, for an object that
 * shares the core: a Value, a `Repl`. Its traverse slot reports it.
 *
 * The collector must see the edge from such an object to the callables
 * on its core (nixidae/nixidae#1084). The state stays the only one to
 * report the callables: one report from each holder would count one
 * reference many times, and the collector would then free a closure
 * that is in use.
 *
 * Set only on an object that Python owns, whose destructor runs with
 * the GIL. A copy does not take it, because a copy can run on any
 * thread.
 */
struct PyStateRef
{
    PyObject * ptr = nullptr;
    PyStateRef() = default;
    PyStateRef(const PyStateRef &) {}
    PyStateRef & operator=(const PyStateRef &) { return *this; }
    ~PyStateRef() { Py_XDECREF(ptr); }

    /**
     * `parent` is the state a live parent holds, when there is one: the
     * reference is then an incref. `nb::find` locks a shard of
     * nanobind's instance registry, and eight threads making values
     * spent most of the cost of this reference there
     * (nixidae/nixidae#1557).
     */
    void take(const EvalCore & core, PyObject * parent = nullptr)
    {
        if (ptr)
            return;
        if (parent) {
            Py_INCREF(parent);
            ptr = parent;
            return;
        }
        const Evaluator * owner = core.owner();
        if (!owner)
            return;
        nb::object state = nb::find(*owner);
        if (state.is_valid())
            ptr = state.release().ptr();
    }
};

/** As `evaluator_tp_traverse`, for a `PyStateRef`. No `tp_clear`: the
 * function and cell in such a cycle carry their own. */
template <typename T>
int state_holder_tp_traverse(PyObject * self, visitproc visit, void * arg)
{
    Py_VISIT(Py_TYPE(self));
    if (!nb::inst_ready(self))
        return 0;
    Py_VISIT(nb::inst_ptr<T>(self)->state_ref().ptr);
    return 0;
}

/** The caster of a `PyStateRef` holder: every one that reaches Python
 * passes here, whichever generated binding or helper returns it. */
template <typename T>
struct StateHolderCaster : nb::detail::type_caster_base<T>
{
    template <typename U>
    static nb::handle from_cpp(U && value, nb::rv_policy policy, nb::detail::cleanup_list * cleanup) noexcept
    {
        nb::handle self = nb::detail::type_caster_base<T>::from_cpp(std::forward<U>(value), policy, cleanup);
        if (self.is_valid() && nb::inst_state(self).second)
            nb::inst_ptr<T>(self)->hold_state();
        return self;
    }
};

// ---- one rooted value ---------------------------------------------

class Bridge
{
public:
    /**
     * `built` marks a value THIS binding made empty, for a caller to
     * fill. Only such a value accepts `stage`.
     *
     * A Nix value is immutable, and `mkList` on an evaluated one
     * rewrites memory the state may hold in a cache and other
     * Bridges may point at - verified: `eval_expr("[1 2 3]")` then an
     * append answered 4. The builders are the one place where
     * rewriting is safe, because nothing else has seen the value yet.
     */
    Bridge(std::shared_ptr<EvalCore> core, nix::Value * value,
           bool built = false)
        : built_(built)
        , core_(std::move(core))
        , root_(make_root(value))
    {
        live_roots().fetch_add(1, std::memory_order_relaxed);
    }

    /**
     * Registers the thread, then lets the root go.
     *
     * This runs on WHICHEVER thread drops the last Python reference,
     * and that is rarely the thread that produced the value: an event
     * loop, a pool worker, the server's reaper. The RootValue is a
     * `shared_ptr` over traceable-allocator memory, so releasing the
     * last share deallocates from the GC heap. Reading needs no
     * registration - a root keeps a value reachable from anywhere -
     * but freeing does.
     *
     * The core needs no registration here: its deleter carries one,
     * so every holder is covered rather than each remembering.
     *
     * The body runs BEFORE the members are destroyed, which is what
     * makes registering here the right place rather than a race with
     * itself.
     */
    ~Bridge()
    {
        gc_register_thread();
        if (root_)
            live_roots().fetch_sub(1, std::memory_order_relaxed);
    }

    // A copy is a second root over the same value, and it counts as
    // one: the count is of ROOTS, not of distinct values.
    Bridge(const Bridge & other)
        : built_(other.built_), core_(other.core_), root_(other.root_),
          by_name_(other.by_name_), staged_(other.staged_),
          staged_attrs_(other.staged_attrs_)
    {
        live_roots().fetch_add(1, std::memory_order_relaxed);
    }

    // A move hands the root over, so the count stays and the moved-from
    // Bridge, with no root, does not count down. Without it nanobind
    // copies every Bridge a method returns: two more atomic writes to
    // the shared core and root counts per value (nixidae/nixidae#1557).
    Bridge(Bridge && other) noexcept
        : built_(other.built_), core_(std::move(other.core_)), root_(std::move(other.root_)),
          by_name_(std::move(other.by_name_)), staged_(std::move(other.staged_)),
          staged_attrs_(std::move(other.staged_attrs_)), state_hint_(std::move(other.state_hint_))
    {
    }

    Bridge & operator=(const Bridge &) = default;

    /**
     * The rooted value, with any staged elements folded in first.
     *
     * Every read goes through here - our own accessors, and the
     * Evaluator when it takes a value as an ARGUMENT - so a staged
     * list can never be observed half-built. Making the fold happen
     * here rather than in each accessor is what makes that true by
     * construction instead of by remembering.
     */
    nix::Value * get() const
    {
        if (!staged_.empty() || !staged_attrs_.empty())
            materialise();
        return rooted(root_);
    }

    nix::EvalState & state() const { return core_->state(); }
    const EvalCore & eval_core() const { return *core_; }

    /**
     * Adds one element to a list that is still being built.
     *
     * A Nix list is IMMUTABLE and sized when it is built, so the
     * obvious `list_append` rebuilds the whole list per call and
     * filling one is quadratic. One element per call is what the WIRE
     * requires - a container of proxies cannot cross - but it does not
     * require one rebuild per call. This stages, and `get()` builds
     * once.
     *
     * Each element is ROOTED as it arrives. A plain vector of
     * `nix::Value *` is memory the collector does not scan, so a
     * staged element with no other reference would be reclaimed
     * between two appends.
     */
    void stage(nix::Value * item) const
    {
        gc_register_thread();
        if (staged_.empty())
            // Seed from what the list already holds. Empty for a
            // fresh `make_list()`, and not for a list that came from
            // anywhere else. Only on the first append of a run: after
            // it, `staged_` is non-empty and IS the list.
            for (auto * elem : rooted(root_)->listView())
                staged_.push_back(make_root(elem));
        staged_.push_back(make_root(item));
    }

    /**
     * Whether this is a list, WITHOUT folding staged elements in.
     *
     * `get()` would materialise, and a caller that materialises before
     * every append pays the rebuild it was avoiding - which is the
     * quadratic coming back through the type check. Anything staged is
     * a list by construction, because only `stage` puts it there.
     */
    bool is_list() const
    {
        return !staged_.empty() || value_type(*rooted(root_)) == nix::nList;
    }

    /** Whether a caller may still fill this value. See the ctor. */
    bool is_builder() const { return built_; }

    /**
     * Nix's own refusal of a value of the wrong type. `forceAttrs`
     * says "expected a set but found an integer" as a `TypeError`, and
     * so does this, so a caller catches one class for both. Nix also
     * prints the value; this does not.
     */
    [[noreturn]] void wrong_arm(nix::ValueType expected, const nix::Value & held) const
    {
        throw nix::TypeError(state(), "expected %s but found %s",
                             nix::showType(expected), nix::showType(held));
    }

    /** As `is_list`, for an attribute set. */
    bool is_attrs() const
    {
        return !staged_attrs_.empty()
               || value_type(*rooted(root_)) == nix::nAttrs;
    }

    /**
     * Sets one attribute on a set that is still being built.
     *
     * An attribute set is immutable too, so the same rebuild-per-call
     * applies and the same staging answers it. Keyed by NAME rather
     * than by Symbol: interning is the state's business and there is
     * no reason to do it before the set is built.
     *
     * Setting a name twice replaces its value, which a map gives for
     * free and matches an attribute set built by assignment.
     */
    void stage_attr(const std::string & name, nix::Value * item) const
    {
        gc_register_thread();
        if (staged_attrs_.empty())
            for (const auto & attr : *rooted(root_)->attrs())
                staged_attrs_.insert_or_assign(
                    std::string(state().symbols[attr.name]),
                    make_root(attr.value));
        staged_attrs_.insert_or_assign(name, make_root(item));
    }

    const std::shared_ptr<EvalCore> & core() const { return core_; }

    /**
     * The underlying value's address, as a number.
     *
     * What makes two wrappers THE SAME node. A fresh wrapper is built
     * for every access, so Python identity says nothing: two wrappers
     * over one value differ, and a wrapper that dies hands its id()
     * to the next one. The VALUE pointer is the identity, and only
     * this file knows where it lives.
     */
    std::uintptr_t identity() const
    {
        return reinterpret_cast<std::uintptr_t>(rooted(root_));
    }

    /** Whether this value sits inside a GC-allocated block. */
    bool is_gc_managed() const
    {
#if NIX_USE_BOEHMGC
        return GC_base(rooted(root_)) != nullptr;
#else
        return false;
#endif
    }

    // -- reading ---------------------------------------------------
    //
    // Every accessor GUARDS. `nix::Value` is a tagged union whose
    // readers are `noexcept` and undefined on the wrong tag - reading
    // `integer()` off a string is not an error, it is a
    // reinterpretation of the payload. The mock checked for us, which
    // is the one place it was flattering: nothing here may go through
    // a bare pointer-to-member.

    /**
     * This value's attributes in NAME order.
     *
     * The FACT no declaration can state: `nix::Bindings` is sorted by
     * Symbol ID, which is INTERNING order - the order a name was
     * first seen anywhere in the process - not alphabetical.
     * `lexicographicOrder` is the accessor that hides it, and it
     * costs a sort.
     *
     * Cached, because a walk reads every index against ONE Bridge and
     * sorting per access would make it quadratic.
     */
    const std::vector<const nix::Attr *> & sorted() const
    {
        const auto * attrs = get()->attrs();
        if (by_name_.size() != attrs->size())
            by_name_ = attrs->lexicographicOrder(state().symbols);
        return by_name_;
    }

    /**
     * One Symbol, rendered.
     *
     * The other fact: a Symbol is a `uint32_t` index into the
     * PRODUCING state's table, so a name cannot be read off the value
     * alone.
     */
    std::string symbol(nix::Symbol s) const
    {
        return std::string(state().symbols[s]);
    }

    /** Interns a name, for a lookup. The state owns the table. */
    nix::Symbol intern(const std::string & name) const
    {
        return state().symbols.create(name);
    }

    /**
     * A sibling value, sharing this one's root and state.
     *
     * It borrows this value's state reference as a hint, which the
     * caster increfs while the method that called `wrap` is still on
     * the stack, so `self` keeps the state alive until then. A copy
     * drops the hint: a stored copy could reach Python after `self`
     * has gone.
     */
    Bridge wrap(nix::Value * v) const
    {
        Bridge sibling(core_, v);
        sibling.state_hint_.ptr = state_.ptr;
        return sibling;
    }

    void hold_state()
    {
        state_.take(*core_, std::exchange(state_hint_.ptr, nullptr));
    }
    const PyStateRef & state_ref() const { return state_; }

private:

    // Whether this binding made the value for a caller to fill.
    bool built_ = false;

    /**
     * Folds staged elements into the value.
     *
     * The two stages are mutually exclusive by construction: a value
     * is a list or an attribute set, and only `stage` and
     * `stage_attr` fill them.
     */
    void materialise() const
    {
        gc_register_thread();
        if (!staged_.empty()) {
            auto builder = state().buildList(staged_.size());
            for (std::size_t i = 0; i < staged_.size(); ++i)
                builder[i] = rooted(staged_[i]);
            rooted(root_)->mkList(builder);
            staged_.clear();
            return;
        }
        auto builder = state().buildBindings(staged_attrs_.size());
        for (const auto & [name, value] : staged_attrs_)
            builder.insert(state().symbols.create(name), rooted(value));
        rooted(root_)->mkAttrs(builder);
        staged_attrs_.clear();
    }

    std::shared_ptr<EvalCore> core_;
    Root root_;
    // Attributes in NAME order, built on first indexed access.
    //
    // nix::Bindings is sorted by Symbol ID, which is INTERNING order -
    // the order the names were first seen anywhere in the process, not
    // alphabetical. `lexicographicOrder` is the accessor that hides
    // that, and it costs a sort.
    //
    // Cached because the tree walk reads name_at(i) and value_at(i)
    // for every i against ONE Bridge, so sorting per access would make
    // a walk quadratic in the number of attributes.
    mutable std::vector<const nix::Attr *> by_name_;
    // Elements of a list still being built, each rooted. See `stage`.
    mutable std::vector<Root> staged_;
    // Attributes of a set still being built. See `stage_attr`.
    mutable std::map<std::string, Root> staged_attrs_;
    PyStateRef state_;
    // Borrowed, never counted, and valid only until `hold_state`. See
    // `wrap`. A move keeps it and a copy drops it.
    struct Hint
    {
        PyObject * ptr = nullptr;
        Hint() = default;
        Hint(const Hint &) {}
        Hint & operator=(const Hint &)
        {
            ptr = nullptr;
            return *this;
        }
        Hint(Hint && other) noexcept : ptr(std::exchange(other.ptr, nullptr)) {}
    };
    Hint state_hint_;
};

inline PyType_Slot value_slots[] = {
    {Py_tp_traverse, reinterpret_cast<void *>(state_holder_tp_traverse<Bridge>)},
    {0, nullptr},
};

}  // namespace huggorm

namespace nanobind::detail {
template <>
struct type_caster<huggorm::Bridge> : huggorm::StateHolderCaster<huggorm::Bridge>
{
};
}  // namespace nanobind::detail

namespace huggorm {

// ---- Evaluator, out of line ---------------------------------------

inline Bridge Evaluator::wrap(nix::Value * v) const
{
    return Bridge(core_, v);
}

/** As `wrap`, for a value a caller may still fill. */
inline Bridge Evaluator::wrap_builder(nix::Value * v) const
{
    return Bridge(core_, v, true);
}

/**
 * What a Python primop's exception says in the Nix error.
 *
 * One of huggorm's typed errors (it has `to_dict`, the duck-type the
 * runtime reads) is a Nix error the primop meant, so its message
 * stands bare, as a C++ primop's would. Any other class is a failure,
 * and its name leads the message. `e.what()` is not used: it carries
 * the Python traceback into every Nix error.
 */
inline std::string primop_failure(const nb::python_error & e)
{
    const std::string message = nb::cast<std::string>(nb::str(e.value()));
    if (nb::hasattr(e.value(), "to_dict"))
        return message;
    const std::string kind =
        nb::cast<std::string>(nb::str(e.type().attr("__name__")));
    return message.empty() ? kind : kind + ": " + message;
}

/** The position a primop's own errors carry. 2.35 passes the call
 * position for exactly that. 2.36 passes a `CallSite` whose position
 * the trace has ALREADY printed, and its contract (`eval.hh`, "Don't
 * make it noisy") says to pass `noPos` instead: an error at the call
 * site prints that position a second time, under the message. */
inline nix::PosIdx error_position(nix::PosIdx pos)
{
    return pos;
}

template <typename Site>
    requires requires(const Site & site) { site.pos; }
nix::PosIdx error_position(const Site &)
{
    return nix::noPos;
}

/**
 * The body of a primop implemented in Python: `register_primop` and
 * `make_primop` both call it. `label` names the function in its
 * errors.
 *
 * GENERIC in the call site and the argument array, because Nix 2.36
 * changed both types of `PrimOpFun` (nixidae/nixidae#592).
 */
inline nix::fun<nix::PrimOpFun> primop_impl(
    std::weak_ptr<EvalCore> weak, std::size_t slot, std::size_t arity,
    std::string label)
{
    return [weak, slot, arity, label](nix::EvalState & state,
                                      auto site,
                                      auto args,
                                      nix::Value & out) {
        const nix::PosIdx pos = error_position(site);
        auto held = weak.lock();
        if (!held)
            state.error<nix::EvalError>("the evaluator is gone")
                .atPos(pos)
                .debugThrow();

        for (std::size_t i = 0; i < arity; ++i)
            state.forceValue(*args[i], pos);

        nb::gil_scoped_acquire gil;
        // Empty once `tp_clear` has run, which happens only for a
        // cycle Python already found unreachable - so nothing
        // should be able to call this. It is checked rather than
        // assumed, because the alternative is calling a null.
        nb::object fn = held->primop(slot);
        if (!fn.is_valid())
            state
                .error<nix::EvalError>(
                    "the Python implementation of %1% was released", label)
                .atPos(pos)
                .debugThrow();
        try {
            // First in, last out: every Python object below is freed
            // while it holds.
            FiberStack fiber_stack;
            nb::list made;
            for (std::size_t i = 0; i < arity; ++i)
                made.append(nb::cast(Bridge(held, args[i])));
            out = *nb::cast<Bridge>(fn(*nb::tuple(made))).get();
        } catch (nb::cast_error &) {
            // A `cast_error` and not a `python_error`: returning a
            // plain int fails HERE, and catching only the latter
            // would let it escape through C++ evaluation frames.
            state
                .error<nix::EvalError>(
                    "the Python implementation of %1% did not return a "
                    "Value",
                    label)
                .atPos(pos)
                .debugThrow();
        } catch (nb::python_error & e) {
            state.error<nix::EvalError>("%1%", primop_failure(e))
                .atPos(pos)
                .debugThrow();
        }
    };
}

/**
 * Publishes a Python callable as `builtins.<name>`.
 *
 * The direction everything else here runs the other way. Every
 * emitted binding is Python calling C++; this is C++ calling Python,
 * in the middle of an evaluation, on Nix's thread. It is the first
 * such path since the mock went (nixidae/nixidae#597 deleted the last
 * trampoline), and the fact it carries - a foreign evaluator's
 * callback re-entering the interpreter - is one no declaration can
 * express. Generated code CALLS it, which is what makes it a helper.
 *
 * WEAK, not shared. A `Bridge` needs the `EvalCore` that owns this
 * very state, so a callback capturing a share would make the state
 * own a callback that owns the state. Nothing would free either, and
 * `live_roots()` would not see it because no ROOT leaks. An expired
 * lock means the state is being destroyed, and a primop of a
 * destroyed state cannot be running - so that branch is unreachable
 * rather than merely unlikely, and it says so if it ever fires.
 *
 * FORCED BEFORE THE GIL. A primop receives thunks, and forcing one is
 * arbitrary evaluation - it can import files and call other primops.
 * Doing that while holding the GIL would stall every other Python
 * thread for the length of it, which is the exact cost every emitted
 * binding releases the GIL to avoid.
 *
 * Arguments cross as `Bridge`, which ROOTS each one, so a Python
 * object outliving the call retains its argument rather than
 * dangling. nixidae/nixidae#570 argued for a borrowed view that refuses to
 * outlive the call; the root is why none is needed.
 *
 * A registration lasts as long as the state. The state owns the
 * `PrimOp` (`ownPrimOp`, nix-evalstate-owns-primops.patch) and frees it
 * with itself; the callable lives in the core's slot, which the core
 * drops with the state.
 *
 * Errors go out the way `primops.cc` sends them, at
 * `error_position`: the call position on 2.35, as its primops do,
 * and `noPos` on 2.36, as its `CallSite` contract asks.
 */
inline void Evaluator::register_primop(const std::string & name,
                                       std::size_t arity,
                                       nb::object fn) const
{
    // `EvalCore::evaluated` says why.
    if (core_->evaluated())
        throw std::logic_error(
            "register_primop: this state has evaluated, and builtins can change only before its first evaluation");
    std::weak_ptr<EvalCore> weak = core_;
    // The core OWNS the callable and the lambda carries an index, so
    // the only strong Python reference is one a `tp_clear` slot can
    // drop. Capturing `fn` here instead is what made the cycle in
    // nixidae/nixidae#630, and no `weak_ptr` fixes that: the arm that closes
    // it runs from C++ memory into Python, which is the direction
    // Python's collector cannot follow.
    const std::size_t slot = core_->hold_primop(std::move(fn));
    nix::PrimOp op{
        .name = name,
        // `args` stays empty on purpose. Upstream computes `arity`
        // from it when it is set, and names there are for
        // documentation this binding does not carry.
        .arity = arity,
        .impl = primop_impl(weak, slot, arity, "builtins." + name),
    };
    auto & state = core_->state();
    (state.*get(AddPrimOp{}))(std::move(op));

    // SORT, or the primop is registered and cannot be found.
    //
    // `addPrimOp` APPENDS to both structures and sorts neither.
    // Upstream gets away with it because `createBaseEnv` sorts once
    // when it has added them all, and says why (`primops.cc:5449`):
    //
    //     /* Now that we've added all primops, sort the `builtins'
    //        set, because attribute lookups expect it to be sorted. */
    //
    // Registering on a LIVE state runs after that, so both containers
    // are left out of order and an attribute lookup binary-searches
    // past the new name.
    //
    // Measured, not reasoned about. Without this, one gate failed and
    // six passed - the six by luck, because a freshly interned symbol
    // usually sorts last anyway. The failure is the shape worth
    // recognising:
    //
    //     error: attribute 'wrong' missing
    //            Did you mean wrong?
    //
    // The lookup missed and the SUGGESTION engine found it, because
    // one binary-searches and the other scans. A binding that shipped
    // without this would work almost always.
    const_cast<nix::Bindings *>(state.getBuiltins().attrs())->sort();
    state.staticBaseEnv->sort();
}

/**
 * A Python callable as a Nix function value, under no name in
 * `builtins`. The callable lives as long as the state, as a
 * registered one does, so each call keeps one more.
 *
 * The state owns the `PrimOp`, as it owns one `addPrimOp` makes, so
 * neither outlives the state nor leaks after it.
 */
inline Bridge Evaluator::make_primop(const std::string & name,
                                     std::size_t arity,
                                     nb::object fn) const
{
    const std::size_t slot = core_->hold_primop(std::move(fn));
    auto * made = alloc();
    made->mkPrimOp(core_->state().ownPrimOp(nix::PrimOp{
        .name = name,
        .arity = arity,
        .impl = primop_impl(core_, slot, arity, name),
    }));
    return wrap(made);
}

// ---- one REPL scope -----------------------------------------------

/**
 * A Nix environment that later expressions see, as `nix repl` keeps
 * one. `nix::NixRepl` holds the same three things, and `env_size` is
 * its `envSize`. huggorm links libcmd, but `NixRepl` is defined only
 * in `repl.cc`: `repl.hh` exposes `AbstractNixRepl`, whose one entry
 * is the interactive `mainLoop`, so no call evaluates one line.
 *
 * THE ROOT IS THE TRAP. `allocEnv` returns collector memory, and this
 * struct lives in the Python heap, which Boehm does not scan. A plain
 * `nix::Env *` member lets a collection free the environment and every
 * binding in it. The pointer lives in a traceable allocation instead,
 * which is how `nix::allocRootValue` keeps a value.
 *
 * Not copyable: a copy would share the environment and count its
 * slots apart, so two scopes would write the same slot.
 */
struct Repl
{
    static constexpr std::size_t env_size = 32768;

    explicit Repl(std::shared_ptr<EvalCore> owner)
        : core(std::move(owner))
        , static_env(std::make_shared<nix::StaticEnv>(nullptr, core->state().staticBaseEnv))
        , env(std::allocate_shared<nix::Env *>(traceable_allocator<nix::Env *>(),
                                               &core->state().mem.allocEnv(env_size)))
    {
        (*env)->up = &core->state().baseEnv;
        count_when_collected(*env);
    }

    Repl(const Repl &) = delete;
    Repl & operator=(const Repl &) = delete;
    Repl(Repl &&) = default;

    /** Registers the thread before the root goes, as `~Bridge` does. */
    ~Repl() { gc_register_thread(); }

    nix::EvalState & state() const { return core->state(); }
    const EvalCore & eval_core() const { return *core; }

    Bridge wrap(nix::Value * v) const { return Bridge(core, v); }

    // A Value this makes finds its state through the `EvalState`
    // object, so the `Repl` keeps that alive (nixidae/nixidae#1085).
    void hold_state() { py_state.take(*core); }
    const PyStateRef & state_ref() const { return py_state; }

    std::shared_ptr<EvalCore> core;
    std::shared_ptr<nix::StaticEnv> static_env;
    std::shared_ptr<nix::Env *> env;
    std::size_t displ = 0;
    PyStateRef py_state;
};

inline PyType_Slot repl_slots[] = {
    {Py_tp_traverse, reinterpret_cast<void *>(state_holder_tp_traverse<Repl>)},
    {0, nullptr},
};

}  // namespace huggorm

namespace nanobind::detail {
template <>
struct type_caster<huggorm::Repl> : huggorm::StateHolderCaster<huggorm::Repl>
{
};
}  // namespace nanobind::detail

namespace huggorm {

/** The name and the set of `a.b.c` without its last select. */
struct ReplSelection
{
    std::string name;
    Bridge attrs;

    nix::EvalState & state() const { return attrs.state(); }
    const EvalCore & eval_core() const { return attrs.eval_core(); }
};

inline nix::EvalState & LockedFlake::state() const
{
    return core->state();
}

inline Repl Evaluator::repl() const
{
    gc_register_thread();
    return Repl(core_);
}

}  // namespace huggorm
