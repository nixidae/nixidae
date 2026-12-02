#pragma once

/**
 * A derivation's inputs as two sets, whatever the lane.
 *
 * 2.35 keeps `inputSrcs` and `inputDrvs`. 2.36 keeps one `inputs` set,
 * and `FullInputs::fromSet` is upstream's own split back into the two.
 * `FullInputs` is a type in a namespace 2.35 lacks, and a type name
 * cannot wait for instantiation the way a call can, so the test is
 * for the header that declares it.
 */

#include "nix/store/derivations.hh"

#if __has_include("nix/store/derivation/full-inputs.hh")
#  include "nix/store/derivation/full-inputs.hh"
#  define HUGGORM_FULL_INPUTS 1
#endif

/*
 * The ATerm codec. 2.36 moves it to free functions in `derivation/aterm.hh`;
 * 2.35 and Determinate keep `parseDerivation` and `Derivation::unparse`.
 */
#if __has_include("nix/store/derivation/aterm.hh")
#  include "nix/store/derivation/aterm.hh"
#  define HUGGORM_ATERM_FREE 1
#endif

namespace huggorm {

/** A `.drv` file's text as a derivation named `name`. */
inline nix::Derivation parse_derivation(const nix::StoreDirConfig & store, std::string text, std::string_view name)
{
#ifdef HUGGORM_ATERM_FREE
    return nix::derivation::parse(store, std::move(text), name);
#else
    return nix::parseDerivation(store, std::move(text), name);
#endif
}

/** The text of a `.drv` file, as `writeDerivation` writes it. */
inline std::string unparse_derivation(const nix::StoreDirConfig & store, const nix::Derivation & drv)
{
#ifdef HUGGORM_ATERM_FREE
    return nix::derivation::unparse(drv, store);
#else
    return drv.unparse(store, false);
#endif
}

/** Store paths the build reads that no derivation makes. */
inline nix::StorePathSet input_srcs(const nix::Derivation & drv)
{
#ifdef HUGGORM_FULL_INPUTS
    return nix::derivation::FullInputs::fromSet(drv.inputs).srcs;
#else
    return drv.inputSrcs;
#endif
}

/** A `BasicDerivation`'s inputs: 2.36 names the set `inputs`. */
inline const nix::StorePathSet & input_srcs(const nix::BasicDerivation & drv)
{
#ifdef HUGGORM_FULL_INPUTS
    return drv.inputs;
#else
    return drv.inputSrcs;
#endif
}

/** A derivation as a daemon reads one from a `BuildDerivation` request. */
inline nix::BasicDerivation read_derivation(nix::Source & in, const nix::StoreDirConfig & store, std::string_view name)
{
    nix::BasicDerivation drv;
#ifdef HUGGORM_ATERM_FREE
    nix::derivation::read(in, store, drv, name);
#else
    nix::readDerivation(in, store, drv, name);
#endif
    return drv;
}

/** The derivations the build needs, and which of their outputs. */
inline auto input_drvs(const nix::Derivation & drv)
{
#ifdef HUGGORM_FULL_INPUTS
    return nix::derivation::FullInputs::fromSet(drv.inputs).drvs;
#else
    return drv.inputDrvs;
#endif
}

/**
 * The store path a `DerivedPathMap` keys a derivation by. Nix 2.37 keys
 * it by `DerivationPath`, which holds the path; earlier Nix by the path.
 */
template<typename Key>
const nix::StorePath & drv_key_path(const Key & key)
{
    if constexpr (requires { key.path; })
        return key.path;
    else
        return key;
}

}  // namespace huggorm
