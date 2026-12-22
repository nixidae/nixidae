"""
nix::Source and nix::Sink: ``huggorm_decl/cpp/serialise.hpp``.

Byte streams, as Nix moves a NAR (nixidae/nixidae#732). A subclass overrides
:meth:`read` or :meth:`write`, and Nix reads or writes through it::

    class Collect(Sink):
        def __init__(self):
            super().__init__()
            self.parts = []

        def write(self, data):
            self.parts.append(data)

    store.nar_from_path(path, Collect())

A Python store's override gets one Nix made, which reads or writes the
stream Nix holds. It is valid only during that call; after it, :meth:`read`
and :meth:`write` raise.

An async program passes an object with an async :meth:`write` or :meth:`read`
instead (:obj:`AsyncSink`, :obj:`AsyncSource`), and so does a remote client:
the method runs on the loop of the call that reads it (nixidae/nixidae#740).
"""

from huggorm_dsl.declare import (
    U64,
    Bint,
    Bytes,
    Cxx,
    Local,
    Path,
    binding,
    calls_back,
    header,
    in_process,
    needs,
    posted,
    virtual,
)


@in_process
@calls_back
@header(Local("huggorm_decl/cpp/serialise.hpp"))
@binding(cxx="huggorm::Sink", threading="pool", blocking=True)
class Sink:
    """Where Nix writes bytes."""

    def __init__(self) -> None:
        """A sink a subclass makes: :meth:`write` is the subclass's."""

    @virtual
    @posted
    def write(self, data: Bytes) -> None:
        """Take the next bytes.

        Nix does not wait for an async :meth:`write`: the call queues it and
        goes on. A failed write stops the writes after it, and fails
        the call later, at a following write or at the call's end."""


@in_process
@calls_back
@header(Local("huggorm_decl/cpp/serialise.hpp"))
@binding(cxx="huggorm::Source", threading="pool", blocking=True)
class Source:
    """Where Nix reads bytes from."""

    def __init__(self) -> None:
        """A source a subclass makes: :meth:`read` is the subclass's."""

    @virtual
    def read(self, n: U64) -> Bytes:
        """At most *n* bytes, and at least one. ``b""`` ends the stream."""


@needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("nix/util/archive.hh"))
def dump_path(path: Path, sink: Sink) -> None:
    """Write the file system object at *path* as a NAR into *sink*, as
    ``nix nar pack`` does. A symlink is not followed."""
    Cxx("""
        huggorm::SinkBuffer buffered{sink};
        nix::dumpPath(path, buffered);
        buffered.flush();
    """)


@needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("nix/util/archive.hh"))
def restore_path(path: Path, source: Source) -> None:
    """Unpack the NAR that *source* gives at *path*, which must not
    exist, as ``nix-store --restore`` does. A stream Nix refuses raises
    in Nix's words, and what was unpacked before the refusal stays.
    Reads nothing after the NAR's end."""
    Cxx("huggorm::restore_path(path, source);")


@needs(Local("huggorm_decl/cpp/serialise.hpp"))
def read_string(source: Source) -> Bytes:
    """Read one string from *source* as the wire carries it: ``readString``,
    a length, the bytes, and zero padding to a multiple of eight. Nix
    refuses padding that is not zero. Reads nothing after the padding."""
    Cxx("""
        auto s = nix::readString(source);
        return nb::bytes(s.data(), s.size());
    """)


@needs(Local("huggorm_decl/cpp/serialise.hpp"))
def read_bool(source: Source) -> Bint:
    """Read one flag from *source*: ``readNum<bool>``, the reader of
    ``source >> flag``. A number above 1 raises in Nix's words."""
    Cxx("return nix::readNum<bool>(source);")


@needs(Local("huggorm_decl/cpp/serialise.hpp"))
def read_int(source: Source) -> U64:
    """Read one number from *source*: ``readInt``, which is
    ``readNum<unsigned int>``. A number above 2^32 - 1 raises in Nix's
    words."""
    Cxx("return nix::readInt(source);")


@needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("nix/util/archive.hh"))
def copy_nar(source: Source, sink: Sink) -> None:
    """Copy one NAR from *source* into *sink*, as ``copyNAR`` does. Nix
    checks the bytes as :func:`restore_path` checks them, and stops at the
    NAR's end, so what follows stays in *source*."""
    Cxx("""
        huggorm::SinkBuffer buffered{sink};
        nix::copyNAR(source, buffered);
        buffered.flush();
    """)
