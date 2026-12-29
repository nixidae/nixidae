"""
nix::DrvOutput and nix::Realisation: ``nix/store/realisation.hh``.

What a CA derivation's output turned out to be. A derivation whose
output is content-addressed does not know its own output path until it
has been built, so the store keeps a mapping - and these two types are
the two halves of it: a KEY you can ask with, and an ANSWER.

Two classes in one file because the header declares both and neither
means anything alone. :class:`DrvOutput` is the key: which derivation, and
which of its outputs. :class:`Realisation` is what the store found.
"""

from huggorm_decl.decl.hash import Hash
from huggorm_decl.decl.path import StorePath
from huggorm_decl.decl.signature import Signature
from huggorm_dsl.declare import (
    NIX_2_35,
    Cxx,
    Local,
    Opt,
    Str,
    StrView,
    Vec,
    binding,
    header,
    instant,
    local,
    needs,
    produced,
    reads,
    threading,
    wire_value,
)


@header(Local("nix/store/realisation.hh"))
@binding(
    cxx="nix::DrvOutput",
    # Two members the object already owns.
    threading="pool",
    blocking=False,
)
@wire_value(
    # nix::DrvOutput defaults both operators over exactly these two
    # members, so the C++ comparison and the declared parts agree -
    # which is what makes `compare="cxx"` safe here and not on
    # Realisation below.
    compare="cxx",
    order=True,
    text="to_string",
)
class DrvOutput:
    """Which output of which derivation - the KEY of a realisation.

    Nix 2.34 names the derivation by its "hash modulo", which lets two
    derivations that differ only in something irrelevant share an
    output. Nix 2.35 names it by its store path.

    Constructible, because a caller builds one to ASK. That is the
    whole of its job.
    """

    # WIRE ORDER: the two facts, in the order the rendering states them.

    if NIX_2_35:

        def __init__(self, drv_path: StorePath, output_name: Str) -> None:
            """Name an output of a derivation, by the derivation's
            store path and the output's name."""
            Cxx("new (self) nix::DrvOutput{drv_path, output_name};")

        @reads("drvPath")
        def drv_path(self) -> StorePath:
            """The derivation's store path."""
    else:

        def __init__(self, drv_hash: Hash, output_name: Str) -> None:
            """Name an output of a derivation, by the derivation's hash
            modulo and the output's name."""
            Cxx("new (self) nix::DrvOutput{drv_hash, output_name};")

        @reads("drvHash")
        def drv_hash(self) -> Hash:
            """The derivation's hash modulo.

            A :class:`Hash`, so its algorithm is a field rather than a prefix
            on a string."""

    @reads("outputName")
    def output_name(self) -> Str:
        """Which output - ``out``, ``dev``, ``man``."""

    @local
    @instant
    def to_string(self) -> Str:
        """``<derivation>!<output-name>``, upstream's own spelling: the
        hash in base16 with its algorithm on 2.34, the derivation's
        base name on 2.35."""


@produced
@header(Local("nix/store/realisation.hh"))
@binding(
    cxx="nix::Realisation",
    # Every accessor reads memory the object already owns.
    threading="pool",
    blocking=False,
)
@wire_value(
    # PARTS, not `compare="cxx"`, and this one is not a preference.
    #
    # nix::UnkeyedRealisation compares on `outPath` ALONE - upstream
    # writes `GENERATE_CMP(UnkeyedRealisation, me->outPath)` with the
    # comment "TODO sketchy that it avoids signatures" - and
    # Realisation's defaulted operators inherit that, so two of these
    # differing only in who signed them are equal in C++.
    #
    # The binding cannot follow that, because `__hash__` is derived
    # from the declared PARTS and signatures are one. Two objects that
    # compared equal would hash differently, which breaks the one
    # invariant Python asks of a value. So equality is over the parts,
    # and it disagrees with upstream about a case upstream calls
    # sketchy.
    compare="parts",
)
class Realisation:
    """What a CA derivation's output turned out to be.

    A VALUE: what the store's database said when it was asked, or
    what a caller hands :meth:`Store.register_drv_output`.

    UPSTREAM keeps two types where this keeps one.
    ``queryRealisation`` answers an :class:`UnkeyedRealisation` - the key is
    redundant, because you just passed it - and ``nix::Realisation`` is
    that plus the key. The binding hands back the KEYED one, so a
    value that crosses a wire or sits in a list still knows what it is
    the realisation OF. Re-attaching the key is not an invention: it
    is the key the caller asked with.
    """

    # WIRE ORDER: what it is, what it is, and who says so.

    def __init__(self, id: DrvOutput, out_path: StorePath, signatures: Opt[Vec[Signature]] = None) -> None:
        """Say that output *id* turned out to be *out_path*."""
        Cxx("new (self) nix::Realisation{{out_path, huggorm::signature_set(signatures)}, id};")

    @reads("id")
    def id(self) -> DrvOutput:
        """Which output of which derivation this realises."""

    @reads("outPath")
    def out_path(self) -> StorePath:
        """The store path that output turned out to be.

        This is the whole point of the type. A CA derivation cannot
        know its own output path before it is built, so the store
        remembers."""

    @needs(Local("huggorm_decl/cpp/signature.hpp"))
    def signatures(self) -> Vec[Signature]:
        """Who vouched for this realisation.

        A realisation is a claim that building a derivation produced a
        particular path, and a signature is somebody standing behind
        that claim - which is what lets one machine trust another's
        CA build without repeating it.

        Sorted, because Nix keeps them in a set and the order is that
        set's."""
        Cxx("return huggorm::signature_list(self.signatures);")


@produced
@header(Local("nix/store/realisation.hh"))
@binding(
    cxx="nix::UnkeyedRealisation",
    threading="pool",
    blocking=False,
)
@wire_value(
    # PARTS, for `Realisation`'s reason: upstream compares on
    # `outPath` alone.
    compare="parts",
)
class UnkeyedRealisation:
    """What one output of a build turned out to be, without the key.

    Nix 2.35 answers a build with these, keyed by output name,
    because the caller already holds the derivation. Every version
    reads a binary cache's build-trace file as one."""

    @reads("outPath")
    def out_path(self) -> StorePath:
        """The store path that output turned out to be."""

    @needs(Local("huggorm_decl/cpp/signature.hpp"))
    def signatures(self) -> Vec[Signature]:
        """Who vouched for it. Sorted, as Nix's set keeps them."""
        Cxx("return huggorm::signature_list(self.signatures);")

    @staticmethod
    def _from_parts() -> UnkeyedRealisation:
        """Rebuild one from the parts that crossed."""
        Cxx("""
            return nix::UnkeyedRealisation{
                out_path, huggorm::signature_set(signatures)};
        """)


@needs(Local("nix/store/realisation.hh"), Local("nlohmann/json.hpp"))
@threading("pool")
def parse_build_trace_value(text: StrView) -> UnkeyedRealisation:
    """Read *text* as a binary cache's build-trace file, as
    ``BinaryCacheStore::queryRealisationUncached`` does: ``nlohmann::json::parse``,
    then the :class:`UnkeyedRealisation` it holds.

    The file is ``realisations/<id>.doi`` on 2.34 and
    ``build-trace-v2/<drv>/<output>.doi`` from 2.35. Raises :exc:`JSONError` for
    text that is no JSON, and :exc:`NixError` in Nix's words for a field Nix
    refuses."""
    Cxx("return nlohmann::json::parse(text).get<nix::UnkeyedRealisation>();")


@needs(Local("nix/store/realisation.hh"), Local("nlohmann/json.hpp"))
@threading("pool")
def parse_realisation(text: StrView) -> Realisation:
    """Read *text* as the JSON of a keyed realisation: ``nlohmann::json::parse``,
    then the :class:`Realisation` it holds.

    On 2.34 the object is ``{"id": "<hash>!<output>", "outPath", "signatures"}``,
    the shape the daemon protocol carries as one string
    (``CommonProto::Serialise<Realisation>::read``). From 2.35 it is
    ``{"key": {"drvPath", "outputName"}, "value": {"outPath", "signatures"}}``.
    Raises :exc:`JSONError` for text that is no JSON, and :exc:`NixError` in Nix's
    words for a field Nix refuses, without the trace the protocol reader
    adds."""
    Cxx("return nlohmann::json::parse(text).get<nix::Realisation>();")


if not NIX_2_35:

    @needs(Local("nix/store/realisation.hh"))
    @threading("pool")
    def parse_drv_output(text: StrView) -> DrvOutput:
        """Read ``<hash>!<output>`` as ``DrvOutput::parse`` does, the reader of
        the daemon protocol: the hash as ``Hash::parseAnyPrefixed`` reads it,
        and everything after the first ``!`` as the output name. 2.35 names
        the derivation by its store path, and its parser needs a store."""
        Cxx("return nix::DrvOutput::parse(std::string{text});")
