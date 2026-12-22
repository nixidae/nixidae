"""
The first binding of a REAL Nix type (nixidae/nixidae#552).

nix::StorePath is the smallest thing that proves the whole chain:
pkg-config linkage against libnixstore, a namespaced C++ class, a
constructor that validates and throws, and accessors returning views
into the object's own storage.

It stands beside the mock's StorePath rather than replacing it. The
mock still backs everything else, and a spike that broke the working
surface would prove nothing.
"""

from huggorm_dsl.declare import (
    I64,
    Bint,
    Bytes,
    Cxx,
    Field,
    Local,
    Opt,
    Str,
    StrView,
    Vec,
    binding,
    binds,
    cxx_name,
    header,
    local,
    needs,
    produced,
    reads,
    startup,
    translator,
    wire_read,
    wire_value,
)


# 100% C++, by decision: the C API is not feature complete, so it is
# not a fallback for the awkward cases either.
@header(Local("nix/store/path.hh"))
@binding(
    # nix::StorePath deletes its default constructor. That costs
    # nothing: the binding reaches it through a pointer that starts
    # NULL and a factory assigns, never by default-constructing.
    cxx="nix::StorePath",
    # libstore holds a set of these, not a vector - queryValidPaths,
    # computeFSClosure and addToStore all take StorePathSet. The wire
    # carries a list, so every `list[StorePath]` parameter converts,
    # and saying it here is what stops a dozen call sites saying it.
    collection="nix::StorePathSet",
    # pool: nothing here blocks or touches shared state.
    threading="pool",
    # Every method is a substring of a string already in memory, so
    # there is nothing to release the GIL for and no thread to hop to.
    blocking=False,
)
@wire_value(
    # The base name IS the value, so the one field is read by the one
    # accessor that renders it whole.
    fields=(Field("base_name", read="to_string"),),
    # nix::StorePath defaults operator== and operator<=>, so the
    # binding declares them rather than comparing base names in
    # Python: if upstream ever gives a store path a second field, this
    # follows without an edit.
    compare="cxx",
    order=True,
    text="to_string",
)
class StorePath:
    """A real nix::StorePath.

    Constructible, unlike the mock's StorePath, because the real class
    has a public constructor that takes a base name and validates it.
    That is the honest surface: ``StorePath("<hash>-<name>")`` either
    gives a store path or raises."""

    # `base_name`, because nix/store/path.hh:45 declares
    # `StorePath(std::string_view baseName)` and the rule is to follow
    # Nix unless there is a reason not to. `path` also reads badly
    # beside the class's own `name()` accessor - `name` is the part
    # after the hash, and a base name is the whole of it.
    def __init__(self, base_name: Str) -> None:
        """Raises when the name is not a store path. The message comes
        from libstore, which is the whole point of binding it."""
        ...

    # Every accessor returns a view INTO the object's own string, which
    # is what StrView says. The emitter copies before anything reaches
    # Python: a view outliving its owner is a dangling pointer, not an
    # exception.
    def to_string(self) -> StrView:
        """The full base name, '<hash>-<name>'."""
        # A body, not a member pointer: Nix 2.37 overloads `to_string` on
        # `const &` and `&&`, so `&StorePath::to_string` names no one function.
        Cxx("return self.to_string();")

    def name(self) -> StrView:
        """The part after the hash."""
        ...

    @cxx_name("hashPart")
    def hash_part(self) -> StrView:
        """The 32-character base-32 hash."""
        ...

    @cxx_name("isDerivation")
    def is_derivation(self) -> Bint:
        """Whether the name ends in '.drv'."""
        ...


# --- what an error carries beyond its message -----------------------

# Declared here because this module holds the translator, and a record
# is visible only in the unit that declares it. Every other module
# imports this one, so its translator serves the whole process.


@produced
@binding(threading="pool", blocking=False)
@wire_value()
class Position:
    """A place in Nix source: a file, a line and a column."""

    # The wire reads `file_bytes`: a path is bytes the filesystem
    # raised, and the wire carries them as they are.
    @wire_read("file_bytes")
    def file(self) -> Str:
        """The file, or Nix's name for a string or stdin.

        A byte that is no UTF-8 reads as a lone surrogate
        (``cpp/strings.hpp``); :meth:`file_bytes` gives the bytes."""

    def line(self) -> I64:
        """The line."""

    def column(self) -> I64:
        """The column."""

    @local
    @reads("file")
    def file_bytes(self) -> Bytes:
        """The bytes of :meth:`file`, exactly as the filesystem raised them."""


@produced
@binding(threading="pool", blocking=False)
@wire_value()
class Trace:
    """One frame of an evaluation trace, ``--show-trace``'s unit."""

    # Like the file's: a hint quotes paths Nix raised as bytes.
    @wire_read("hint_bytes")
    def hint(self) -> Str:
        """What Nix was doing, such as "while evaluating the attribute
        'x'". It carries Nix's escape sequences.

        A byte that is no UTF-8 reads as a lone surrogate
        (``cpp/strings.hpp``); :meth:`hint_bytes` gives the bytes."""

    def pos(self) -> Opt[Position]:
        """Where, or None when the frame has no position."""

    @local
    @reads("hint")
    def hint_bytes(self) -> Bytes:
        """The bytes of :meth:`hint`, exactly as Nix raised them."""


@produced
@binding(threading="pool", blocking=False)
@wire_value()
class ErrorInfo:
    """What ``nix::ErrorInfo`` holds, beside the rendered message.

    Capped, because an error crosses the wire in a status header:
    32 trace frames and 4096 bytes for each string."""

    def level(self) -> I64:
        """``nix::Verbosity``: 0 error, 1 warn, and upward."""

    # A message is bytes Nix raised, so the wire reads the bytes.
    @wire_read("msg_bytes")
    def msg(self) -> Str:
        """The message alone, with no position and no trace. It
        carries Nix's escape sequences.

        ``throw`` carries whatever string it was given, and a byte
        that is no UTF-8 reads as a lone surrogate (``cpp/strings.hpp``);
        :meth:`msg_bytes` gives the bytes."""

    @local
    @reads("msg")
    def msg_bytes(self) -> Bytes:
        """The bytes of :meth:`msg`, exactly as Nix raised them."""

    def pos(self) -> Opt[Position]:
        """Where the error is, or None when Nix gave no position."""

    def is_from_expr(self) -> Bint:
        """Whether a Nix expression raised it with ``throw`` or
        ``abort``."""

    def status(self) -> I64:
        """The exit status Nix's CLI gives for this error."""

    def traces(self) -> Vec[Trace]:
        """The evaluation trace, in the order Nix prints it: the
        outermost frame first. Past 32 frames, the outermost ones go,
        because the frames nearest the error say the most."""

    def truncated(self) -> Bint:
        """Whether Nix held more frames than :meth:`traces` does."""

    @wire_read("suggestions_bytes")
    def suggestions(self) -> Vec[Str]:
        """Nix's "did you mean" names, the best match first.

        A byte that is no UTF-8 reads as a lone surrogate
        (``cpp/strings.hpp``); :meth:`suggestions_bytes` gives the bytes."""

    @local
    @reads("suggestions")
    def suggestions_bytes(self) -> Vec[Bytes]:
        """The suggestions as bytes, exactly as Nix raised them."""


@header(Local("huggorm_decl/cpp/error_info.hpp"))
# `pool`: the handle is data. The one step that reads a source file,
# rendering a frame's code, is an `EvalState` method (nixidae/nixidae#1300).
@binding(cxx="huggorm::NativeError", threading="pool", blocking=False)
class NativeError:
    """Nix's own error behind a :exc:`NixError`, with every frame, for a
    caller that adds frames and has Nix render the result."""

    def __init__(self, format_string: Str, args: Vec[Str]) -> None:
        """An error of the caller's own, as Nix makes one: each ``%s``
        in *format_string* takes the next of *args*, in magenta."""
        Cxx("new (self) huggorm::NativeError{huggorm::NativeError::Held(huggorm::hint(format_string, args))};")

    def info(self) -> ErrorInfo:
        """What the error holds, as :attr:`NixError.info` reads it."""
        Cxx("return huggorm::info_record<huggorm::ErrorInfo>(self.error.held());")

    def add_trace(self, pos: Opt[SourcePos], format_string: Str, args: Vec[Str]) -> NativeError:
        """This error with one more frame, outside the others, as Nix
        adds one while an error passes up through it. The hint is
        formatted as the constructor formats a message."""
        Cxx("""
            auto traced = self;
            traced.error.addTrace(pos ? std::shared_ptr<const nix::Pos>(pos->pos) : nullptr, huggorm::hint(format_string, args));
            return traced;
        """)


@produced
@header(Local("huggorm_decl/cpp/error_info.hpp"))
# `pool` as `NativeError` is: reading the source it points into is a
# render, which is an `EvalState` method.
@binding(cxx="huggorm::SourcePos", threading="pool", blocking=False)
class SourcePos:
    """A place in Nix source as Nix holds it, with its origin, so a
    frame at it renders the code there."""

    def position(self) -> Opt[Position]:
        """The file, line and column, or None when Nix holds no place."""
        Cxx("return huggorm::position_of<huggorm::Position>(self.pos);")


# --- what the module does before a caller exists -------------------

# Neither of these is surface. They are declared because this is
# where a module's C++ facts live, and a module that does not bind
# libstore needs neither - which is what the emitter used to assume
# and get wrong.


@needs(Local("huggorm_decl/cpp/libstore.hpp"))
@binds("huggorm::init_libstore")
@startup
def _init_libstore() -> None:
    """Initialise libstore, once, at import.

    libstore does not raise when it has not been initialised: it
    ABORTS the process, with "The program must call nix::initNix()
    before calling any libstore library functions". A binding cannot
    let a caller discover that, so this runs before anything else in
    the module - including the imports, which run another module's
    initialisation.
    """


@needs(Local("huggorm_decl/cpp/errors.hpp"), Local("huggorm_decl/cpp/error_info.hpp"))
@binds("huggorm::translate_nix_error")
@translator
def _translate_nix_error() -> None:
    """Map a nix exception onto the right class in errors.py.

    nix has an exception hierarchy worth keeping - BadStorePath is a
    different answer from InvalidPath - and nanobind's default would
    flatten every one of them to RuntimeError.
    """
