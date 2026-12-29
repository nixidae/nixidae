#pragma once

/**
 * A signature and a key together with the name of the key, on every Nix.
 *
 * Nix up to 2.36, and Determinate Nix, have these types. Nix 2.37 took the
 * name out of them: `nix::crypto` has the bare signature and keys, and each
 * container (`NamedSignatures`, `NamedPublicKeys`) keeps the names. The text
 * `<name>:<base64>` is the same. The types here put the name back, with the
 * members that the older classes have. A declaration cannot say this: it binds
 * a type that exists. The header is the test.
 */

#include <memory>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#if __has_include("nix/store/named-key.hh")
#  include "nix/store/named-key.hh"
#  define HUGGORM_NAMED_KEYS 1
#else
#  include "nix/store/keys.hh"
#  include "nix/util/signature/local-keys.hh"
#endif

namespace huggorm {

#ifdef HUGGORM_NAMED_KEYS

using SignatureSet = nix::NamedSignatures;

struct Signature
{
    std::string keyName;
    std::string sig;

    std::string to_string() const
    {
        return nix::named_signature::render(keyName, bare());
    }

    nix::crypto::Signature bare() const
    {
        return nix::crypto::Signature::fromEd25519(sig);
    }

    auto operator<=>(const Signature &) const = default;
};

class PublicKey
{
    nix::ref<const nix::crypto::PublicKey> key;

    explicit PublicKey(std::pair<nix::KeyName, nix::ref<const nix::crypto::PublicKey>> named)
        : key(std::move(named.second))
        , name(std::move(named.first))
    {
    }

public:
    std::string name;

    explicit PublicKey(std::string_view text)
        : PublicKey(nix::named_public_key::parse(text))
    {
    }

    PublicKey(std::string name, nix::ref<const nix::crypto::PublicKey> key)
        : key(std::move(key))
        , name(std::move(name))
    {
    }

    std::string to_string() const
    {
        return nix::named_public_key::render(name, *key);
    }

    bool verifyDetached(std::string_view data, const Signature & sig) const
    {
        return sig.keyName == name && key->verifyDetached(data, sig.bare());
    }
};

class SecretKey
{
    // Shared, because a bound value is copied and Nix's key is not.
    std::shared_ptr<const nix::crypto::SecretKey> key;

    explicit SecretKey(std::pair<nix::KeyName, std::unique_ptr<nix::crypto::SecretKey>> named)
        : key(std::move(named.second))
        , name(std::move(named.first))
    {
    }

public:
    std::string name;

    explicit SecretKey(std::string_view text)
        : SecretKey(nix::named_secret_key::parse(text))
    {
    }

    static SecretKey generate(std::string_view name)
    {
        nix::key_name::validate(name);
        return SecretKey({std::string(name), nix::crypto::SecretKey::generate()});
    }

    std::string to_string() const
    {
        return nix::named_secret_key::render(name, *key);
    }

    PublicKey toPublicKey() const
    {
        return PublicKey(name, key->getPublicKey());
    }

    Signature signDetached(std::string_view data) const
    {
        return {name, key->signDetached(data).sig};
    }
};

inline std::vector<Signature> signature_list(const SignatureSet & sigs)
{
    std::vector<Signature> out;
    out.reserve(sigs.total_size());
    for (const auto & [name, sig] : sigs.entries())
        out.push_back({name, sig.sig});
    return out;
}

inline SignatureSet signature_set(const std::vector<Signature> & sigs)
{
    SignatureSet out;
    for (auto & sig : sigs)
        out.insert(sig.keyName, sig.bare());
    return out;
}

#else

using nix::PublicKey;
using nix::SecretKey;
using nix::Signature;
using SignatureSet = std::set<nix::Signature>;

inline std::vector<Signature> signature_list(const SignatureSet & sigs)
{
    return {sigs.begin(), sigs.end()};
}

inline SignatureSet signature_set(const std::vector<Signature> & sigs)
{
    return {sigs.begin(), sigs.end()};
}

#endif

/** Whether *sig* signs *info* with a key that this Nix's settings trust. */
template <typename Info, typename Store>
inline bool trusted_signature(const Info & info, const Store & store, const Signature & sig)
{
#ifdef HUGGORM_NAMED_KEYS
    return info.checkSignature(store, nix::getDefaultPublicKeys(), sig.keyName, sig.bare());
#else
    return info.checkSignature(store, nix::getDefaultPublicKeys(), sig);
#endif
}

}  // namespace huggorm
