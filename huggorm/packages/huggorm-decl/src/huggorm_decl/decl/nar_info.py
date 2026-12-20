"""
nix::NarInfo: ``nix/store/nar-info.hh``.

What a binary cache says about one path: the path info, and where the
compressed NAR lies. :meth:`Store.parse_nar_info` reads one from a ``.narinfo``.

Its own value, not a subclass of :class:`PathInfo`: a served class has no
base. :meth:`path_info` is the ``ValidPathInfo`` part, copied whole.

No printer. ``NarInfo::to_string`` asserts a SHA-256 ``FileHash`` and a
compression, and the parser accepts any algorithm, so printing a
parsed ``FileHash: sha1:...`` aborts the process.
"""

from huggorm_decl.decl.hash import Hash
from huggorm_decl.decl.pathinfo import PathInfo
from huggorm_decl.decl.words import CompressionAlgorithm
from huggorm_dsl.declare import (
    NIX_2_35,
    U64,
    Cxx,
    Local,
    Opt,
    Str,
    binding,
    header,
    produced,
    reads,
    wire_value,
)


@produced
@header(Local("nix/store/nar-info.hh"))
@binding(
    cxx="nix::NarInfo",
    # Every accessor reads memory the object already owns.
    threading="pool",
    blocking=False,
)
@wire_value()
class NarInfo:
    """A path as a binary cache describes it.

    Produced, never constructed: it is what a ``.narinfo`` said."""

    # WIRE ORDER.

    def path_info(self) -> PathInfo:
        """The path, its NAR hash and size, references, deriver,
        signatures and content address."""
        Cxx("return static_cast<const nix::ValidPathInfo &>(self);")

    @reads("url")
    def url(self) -> Str:
        """Where the compressed NAR lies, relative to the cache."""

    if NIX_2_35:

        @reads("compression")
        def compression(self) -> Opt[CompressionAlgorithm]:
            """How the NAR at :meth:`url` is compressed. The parser fills
            ``bzip2`` when the file names none, so a parsed one always
            has it."""
    else:

        @reads("compression")
        def compression(self) -> Str:
            """How the NAR at :meth:`url` is compressed, as the file wrote
            it. Nix 2.34 does not check the word, and fills ``bzip2``
            when the file names none."""

    @reads("fileHash")
    def file_hash(self) -> Opt[Hash]:
        """The hash of the compressed NAR, or None."""

    @reads("fileSize")
    def file_size(self) -> U64:
        """The size of the compressed NAR, or 0 when the file names
        none."""

    @staticmethod
    def _from_parts() -> NarInfo:
        """Rebuild one from the parts that crossed."""
        Cxx("""
            nix::NarInfo info{path_info};
            info.url = url;
            info.compression = compression;
            info.fileHash = file_hash;
            info.fileSize = file_size;
            return info;
        """)
