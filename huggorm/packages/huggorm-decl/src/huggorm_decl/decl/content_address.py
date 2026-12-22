"""
nix::ContentAddress: ``nix/store/content-address.hh``.

A MESSAGE rather than a string, for the reason ``decl/hash.py`` gives.
``fixed:r:sha256:1abc...`` is one rendering of two facts - how the bytes
were serialised, and what that serialisation hashed to - and a caller
who wants either should not be splitting a string on colons to get it.

Nesting, and that is the point of doing this at all. The hash inside
is a :class:`Hash`, which is itself two facts; a wire that carried the
rendered string carried three facts glued together and made every
reader take them apart again.

The words of :class:`ContentAddressMethod` are in ``decl/words.py``, with the
other vocabularies. ``nix::ContentAddressMethod`` is behind them and
the declaration says so, which is what lets :meth:`method` read a member
instead of converting - but a StrEnum compiles to nothing, so it has
no extension of its own to live in.
"""

from huggorm_decl.decl.hash import Hash
from huggorm_decl.decl.words import ContentAddressMethod
from huggorm_dsl.declare import (
    Cxx,
    Local,
    Str,
    StrView,
    binding,
    header,
    instant,
    local,
    needs,
    reads,
    threading,
    wire_value,
)


@header(Local("nix/store/content-address.hh"))
@binding(
    cxx="nix::ContentAddress",
    # Two members the object already owns.
    threading="pool",
    blocking=False,
)
@wire_value(
    # nix::ContentAddress defaults both operators upstream.
    compare="cxx",
    order=True,
    text="render",
)
class ContentAddress:
    """How a store object addresses itself by its own contents.

    A path with one of these is named after what it holds rather than
    after the derivation that made it, which is why it needs no
    signature: anybody can recompute the name from the bytes.
    """

    def __init__(self, method: ContentAddressMethod, hash: Hash) -> None:
        """Build one from the method and the hash it produced."""
        Cxx("new (self) nix::ContentAddress{method, hash};")

    # WIRE ORDER: the two facts, in the order the rendering states them.

    @reads("method")
    def method(self) -> ContentAddressMethod:
        """How the bytes were serialised before hashing - ``nar`` for a
        directory, ``flat`` for a single file's contents."""

    @reads("hash")
    def hash(self) -> Hash:
        """The hash of that serialisation.

        A :class:`Hash`, so its algorithm is a field rather than a prefix on
        a string. This is the nesting the message shape buys."""

    # --- the rendering, which is derived from both fields above ------

    @local
    @instant
    def render(self) -> Str:
        """``fixed:r:sha256:<hash>``, or ``text:sha256:<hash>``.

        What ``nix path-info --json`` prints, and what a caller compares
        against a string they were given."""


@needs(Local("nix/store/content-address.hh"))
@threading("pool")
def parse_content_address(text: StrView) -> ContentAddress:
    """Read *text* as ``ContentAddress::parse`` does: the inverse of
    :meth:`ContentAddress.render`.

    ``text:<algo>:<hash>``, or ``fixed:`` with ``r:`` or ``git:`` before the
    algorithm. The hash is Base16, Nix32 or Base64, and carries no
    prefix of its own. ``git:`` needs ``git-hashing``, and ``blake3`` needs
    ``blake3-hashes``. Raises ``UsageError`` in Nix's words otherwise."""
    Cxx("return nix::ContentAddress::parse(text);")
