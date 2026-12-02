#pragma once

/**
 * `nix::Filename` as a `str`: one directory entry's name. Bytes cross as
 * `strings.hpp` casts them.
 *
 * A `str` that is no valid name (empty, `.`, `..`, a `/` or a NUL) does
 * not load, so a Python accessor cannot hand libutil a name its own
 * constructor refuses. nanobind then raises its TypeError and not Nix's
 * message: a caster may not throw.
 */

#include "huggorm_decl/cpp/strings.hpp"
#include "nix/util/filename.hh"

#include <optional>

NAMESPACE_BEGIN(NB_NAMESPACE)
NAMESPACE_BEGIN(detail)

template <> struct type_caster<nix::Filename> {
    // NB_TYPE_CASTER less its `Value value;`: `Filename` has no default
    // constructor, so the value waits in an optional.
    using Value = nix::Filename;
    std::optional<nix::Filename> value;

    static constexpr auto Name = const_name("str");
    template <typename T> using Cast = movable_cast_t<T>;
    template <typename T> static constexpr bool can_cast() { return true; }

    static handle from_cpp(const nix::Filename * name, rv_policy policy, cleanup_list * list) noexcept {
        if (!name)
            return none().release();
        return from_cpp(*name, policy, list);
    }

    bool from_python(handle src, uint8_t flags, cleanup_list * cleanup) noexcept {
        type_caster<std::string> text;
        if (!text.from_python(src, flags, cleanup))
            return false;
        try {
            value.emplace(nix::Filename::fromStringThrowing(std::move(text.value)));
        } catch (...) {
            return false;
        }
        return true;
    }

    static handle from_cpp(const nix::Filename & name, rv_policy, cleanup_list *) noexcept {
        return huggorm::decode_bytes(name.str().data(), name.str().size());
    }

    explicit operator nix::Filename *() { return &*value; }
    explicit operator nix::Filename &() { return *value; }
    explicit operator nix::Filename &&() { return std::move(*value); }
};

NAMESPACE_END(detail)
NAMESPACE_END(NB_NAMESPACE)
