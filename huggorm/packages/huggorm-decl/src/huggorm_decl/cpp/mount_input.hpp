#pragma once

/**
 * `fetchTree` without the primop: fetch an input and mount its tree on an
 * `EvalState` (nixidae/nixidae#1668).
 */

#include <utility>

#include "nix/expr/eval-error.hh"
#include "nix/expr/eval.hh"
#include "nix/expr/primops.hh"
#include "nix/fetchers/fetchers.hh"
#include "nix/fetchers/input-cache.hh"
#include "nix/fetchers/registry.hh"
#include "nix/store/path.hh"
#include "nix/util/configuration.hh"
#include "nix/util/logging.hh"

namespace huggorm {

/**
 * What `EvalState::mountInput` answers. Nix returns the store path and
 * writes the locked attributes into its `input` argument; a declaration
 * has no out-parameter, so this carries both. The path is not derivable
 * from the input: with Determinate's lazy trees it is a random one.
 */
struct MountedInput
{
    nix::StorePath path;
    nix::fetchers::Input input;
};

/**
 * Refuse what `fetchTree` refuses before it fetches (`fetchTree` in
 * `src/libexpr/primops/fetchTree.cc`, a static function nothing else can
 * call): the primop's own experimental feature, read from where Nix
 * registered it; an unlocked input in pure evaluation; a URI that
 * `allowed-uris` does not allow; and a caller's `__final`. No registry
 * lookup: an indirect input names no tree, and the fetch refuses it.
 */
inline void check_fetchable(nix::EvalState & state, const nix::fetchers::Input & input)
{
    for (auto & op : nix::RegisterPrimOp::primOps())
        if (op.name == "fetchTree" && op.experimentalFeature)
            nix::experimentalFeatureSettings.require(*op.experimentalFeature);
    if (state.settings.pureEval && !input.isLocked(state.fetchSettings)) {
        if (input.getNarHash())
            nix::warn(
                "Input '%s' is unlocked (e.g. lacks a Git revision) but is checked by NAR hash. "
                "This is not reproducible and will break after garbage collection or when shared.",
                input.to_string());
        else
            state.error<nix::EvalError>("in pure evaluation mode, 'mount_input' doesn't fetch unlocked input '%s'", input.to_string())
                .debugThrow();
    }
    state.checkURI(input.toURLString());
    if (input.isFinal())
        throw nix::Error("input '%s' is not allowed to use the '__final' attribute", input.to_string());
}

/**
 * The state's fetch of `input`, as `fetchTree` fetches: the one this
 * state holds, or a new one. The input cache keeps it under the input as
 * asked, so the same input answers the same tree and the same lock until
 * the cache is cleared.
 */
inline nix::fetchers::InputCache::CachedResult input_tree(nix::EvalState & state, const nix::fetchers::Input & input)
{
    check_fetchable(state, input);
    return state.inputCache->getAccessor(state.fetchSettings, *state.store, input, nix::fetchers::UseRegistries::No);
}

/**
 * A new fetch of `input`, as one `nix` command makes: the state's input
 * cache is cleared first, and with it the process's cache of git work
 * trees, as `lockFlake`'s caller and `:reload` in `nix repl` clear them.
 * A state lives for days, so without this an edited work tree and a
 * moved branch would answer their first fetch forever.
 */
inline nix::fetchers::InputCache::CachedResult fresh_input_tree(nix::EvalState & state, const nix::fetchers::Input & input)
{
    check_fetchable(state, input);
    state.inputCache->clear();
    return state.inputCache->getAccessor(state.fetchSettings, *state.store, input, nix::fetchers::UseRegistries::No);
}

/**
 * Fetch `input` as `fetchTree` does and mount its tree on `state`.
 * Determinate's `mountInput` also takes `requireLockable`, which its
 * `fetchTree` passes as true. A template, so the arm a lane lacks is
 * never compiled.
 */
template <typename State>
MountedInput mount_input(State & state, const nix::fetchers::Input & input)
{
    auto cached = fresh_input_tree(state, input);
    auto locked = cached.lockedInput;
    auto path = [&] {
        if constexpr (requires { state.mountInput(locked, input, cached.accessor, true); })
            return state.mountInput(locked, input, cached.accessor, true);
        else
            return state.mountInput(locked, input, cached.accessor);
    }();
    return {std::move(path), std::move(locked)};
}

}  // namespace huggorm
