"""
Python exceptions for what real Nix throws.

GENERATED. The source is ``huggorm_decl/decl/errors.py``, which is this
module plus one ``@throws`` marker per class.

The hierarchy mirrors libnixutil's own, because catching by type is the
point: ``nix::BadStorePathName`` derives from :class:`BadStorePath` derives from
``Error``, so a caller who wants any bad path catches the middle one and
a caller who wants only a bad NAME catches the leaf.

That same inheritance ORDERS the translator's catch chain. C++ takes
the first catch that matches, so a base listed before its subclass
swallows it - ``nix::Error`` first would make every one of these a
NixError. Nothing maintains the order; it is computed from the classes
below.

Only what a binding can actually raise lives here. A class with no
``@throws`` gets no catch clause, which is how a Python-only exception stays
in the module without inventing one.

Every class in this module reaches the wire. An error crosses as a
NAME checked against a declared set, which is what keeps a status
message from naming any importable class (nixidae/nixidae#573). The set is
this file: the emitter writes the module and knows where it put it.
"""

from huggorm_decl.decl.path import ErrorInfo, NativeError
from huggorm_dsl.declare import Local, throws


@throws("nix::Error", Local("nix/util/error.hh"))
class NixError(Exception):
    """Anything nix::Error, and the base of everything below.

    Carries the message twice. ``str(e)`` is plain, because escape codes
    are wrong in a traceback and wrong over the wire. ``e.colored`` is
    what libstore actually wrote - the colour exists so an error can be
    printed to a terminal, and stripping it at the boundary would take
    that away from every caller who has one.

    ``e.info`` is the :class:`ErrorInfo` behind the message: the position, the
    evaluation trace and the suggestions. C++ is the only place that
    holds them. None when Python built the error (nixidae/nixidae#637).

    ``e.native`` is Nix's own error, for a caller that adds frames and has
    Nix render it. None when Python built the error. It is outside the
    compared parts. Over a wire it crosses as a handle the server leases
    to the caller (nixidae/nixidae#1300).

    Both strings decode lossily: a message of bytes no decoder
    accepts reads with U+FFFD rather than failing the translation
    and losing the error. The exact bytes stay on the info parts,
    which cross as bytes."""

    # The C++ template that reads each part beyond the two strings off
    # the caught exception, given the part's record type. Inherited,
    # and taken off the emitted module.
    reader = "huggorm::error_info"

    # What crosses the wire, in constructor order: an error is rebuilt
    # as cls(*parts) on the far side. Declared once and inherited,
    # because every error here IS a nix::Error and carries the same two
    # strings. The same word as a wire value's declaration, meaning the
    # same thing - the parts this object can be rebuilt from - though
    # an error travels in a FAULT frame rather than as a result
    # (nixidae/nixidae#573).
    _wire_fields: tuple[tuple[str, object], ...] = (("message", str), ("colored", str), ("info", ErrorInfo | None))
    _local_fields: tuple[tuple[str, object], ...] = (("native", NativeError | None),)

    def __init__(
        self,
        message: str,
        colored: str | None = None,
        info: ErrorInfo | None = None,
        native: NativeError | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.colored = message if colored is None else colored
        self.info = info
        self.native = native

    @property
    def code(self) -> str:
        """The label this error's class travels under.

        The runtime recognises a TYPED error - one it must pass to the
        caller untouched rather than bury in an InternalError - by
        :meth:`to_dict`, and reads :attr:`code` off it. A declared Nix error had
        neither, so every one of them reached an async or rpc caller
        as somebody else's cause and ``except BadStorePath`` worked
        against the compiled binding alone (nixidae/nixidae#603).

        The class NAME, because that is already the identity the wire
        uses: an error crosses as a message type named for its class,
        and a second spelling would be a second name to keep in step.
        Computed rather than written per class, so a new error class
        needs no line here.

        A property rather than nine emitted class attributes. The
        emitter would have derived the same string from the same
        name, in a file that must then be read to learn what a caller
        can already ask the class."""
        return type(self).__name__

    def __eq__(self, other: object) -> bool:
        """Two errors are equal when they are the same class carrying
        the same parts.

        Python compares exceptions by IDENTITY, which is right for an
        exception and wrong for this hierarchy: every class here
        declares :attr:`_wire_fields`, which says it is a thing rebuilt from
        its parts on the far side of a wire. Two of them carrying the
        same parts ARE the same answer, and a round trip that produced
        an unequal object would be reporting a bug it does not have.

        It became load-bearing when a VALUE gained an error field. A
        KeyedBuildResult's :meth:`__eq__` is over its parts, and one of its
        parts is an exception - so without this, two results reporting
        the same failure compare unequal (nixidae/nixidae#608).

        Same CLASS, not a subclass: BadStorePathName is not a
        BadStorePath carrying the same message, and ``except`` is the
        place a hierarchy is meant to be read."""
        if type(other) is not type(self):
            return NotImplemented
        return self.to_dict() == other.to_dict()

    def __hash__(self) -> int:
        """As :meth:`__eq__`, over the same parts.

        Defining :meth:`__eq__` alone would set this to None and make every
        declared error unhashable, which is a thing a caller may
        reasonably want to do with one."""
        return hash((type(self).__name__, tuple(sorted(self.to_dict().items()))))

    def to_dict(self) -> dict[str, object]:
        """This error as its declared parts, for a peer to rebuild.

        The duck-type the runtime looks for. It is emitted beside the
        wrappers and must not know which library it wraps, so it asks
        an error whether it can describe itself rather than testing
        it against a class (nixidae/nixidae#573).

        Derived from :attr:`_wire_fields` rather than naming :attr:`message` and
        :attr:`colored`: a subclass that declares more parts gets them here
        with no edit, and a method that listed the two would be the
        same fact stated twice.

        Each part as itself, not as ``str()`` of it: :attr:`info` is a record,
        and its text is not a part anyone rebuilds from."""
        parts = {name: getattr(self, name) for name, _ in self._wire_fields}
        return {"code": self.code, **parts}


@throws("nix::UsageError", Local("nix/util/error.hh"))
class UsageError(NixError):
    """nix::UsageError - the caller asked for something incoherent."""


@throws("nix::SystemError", Local("nix/util/error.hh"))
class SysError(NixError):
    """nix::SystemError, including its errno-carrying nix::SysError.

    Named for the narrower C++ class rather than the wider one on
    purpose: a Python :exc:`SystemError` would shadow a builtin, and an
    ``except SystemError`` catching the wrong thing is exactly the kind
    of silence this hierarchy exists to remove."""


@throws("nix::Unsupported", Local("nix/store/store-api.hh"))
class Unsupported(NixError):
    """nix::Unsupported - this store cannot do that at all.

    Not a failure of the call: a statement about the store. nix::Store
    gives a default implementation for methods only some stores can
    answer, and that default throws this. A substituter has no list of
    every path it holds, and a binary cache has no directory on this
    filesystem - both are honest, and both are different from an
    operation that went wrong.

    Worth its own class rather than a message to match, because the
    right response usually differs: a caller can fall back to another
    store, and cannot fall back from a genuine error."""


@throws("nix::InvalidPath", Local("nix/store/store-api.hh"))
class InvalidPath(NixError):
    """nix::InvalidPath - the store has no such path.

    Different from BadStorePath, and the pair is worth keeping apart:
    BadStorePath means the STRING is not a store path, this means the
    string is a fine store path and the store does not hold it. One is
    a caller's mistake and the other is a fact about the store, so a
    caller can substitute or build after this and cannot after the
    other."""


@throws("nix::BadStorePath", Local("nix/store/store-dir-config.hh"))
class BadStorePath(NixError):
    """nix::BadStorePath - not a store path."""


@throws("nix::BadStorePathName", Local("nix/store/store-dir-config.hh"))
class BadStorePathName(BadStorePath):
    """nix::BadStorePathName - a store path whose name part is invalid."""


@throws("nix::UnimplementedError", Local("nix/util/error.hh"))
class UnimplementedError(NixError):
    """nix::UnimplementedError - Nix has no implementation of this, on
    this platform or in this build."""


@throws("nix::NoPositionInfo", Local("nix/expr/attr-path.hh"))
class NoPositionInfo(NixError):
    """nix::NoPositionInfo - a package has no ``meta.position``, so no
    file says where it is defined. ``nix edit`` reports it in its own
    words."""


@throws("nix::ParseError", Local("nix/expr/eval-error.hh"))
class ParseError(NixError):
    """nix::ParseError - the text is not a Nix expression.

    A sibling of :class:`EvalBaseError`, as upstream has it: a parse fails
    before any evaluation starts."""


@throws("nix::EvalBaseError", Local("nix/expr/eval-error.hh"))
class EvalBaseError(NixError):
    """nix::EvalBaseError - evaluation stopped, not always because the
    code is wrong.

    Upstream's parent of :class:`EvalError`. It is thrown as itself only by
    a few: ``StackOverflowError`` (``max-call-depth``), ``IFDError`` and
    ``RecoverableEvalError``."""


@throws("nix::EvalError", Local("nix/expr/eval-error.hh"))
class EvalError(EvalBaseError):
    """nix::EvalError - evaluation failed."""


@throws("nix::TypeError", Local("nix/expr/eval-error.hh"))
class NixTypeError(EvalError):
    """nix::TypeError - a value is not the type the operation needs.

    ``Nix`` in the name because a Python :exc:`TypeError` would shadow the
    builtin, as :class:`SysError` explains."""


@throws("nix::UndefinedVarError", Local("nix/expr/eval-error.hh"))
class UndefinedVarError(EvalError):
    """nix::UndefinedVarError - an expression names a variable that no
    scope binds."""


@throws("nix::AssertionError", Local("nix/expr/eval-error.hh"))
class NixAssertionError(EvalError):
    """nix::AssertionError - an ``assert`` was false.

    ``Nix`` in the name because a Python :exc:`AssertionError` would shadow the
    builtin, as :class:`NixTypeError` explains."""


@throws("nix::ThrownError", Local("nix/expr/eval-error.hh"))
class ThrownError(NixAssertionError):
    """nix::ThrownError - ``builtins.throw``. Upstream derives it from
    AssertionError, and so does this."""


@throws("nix::Abort", Local("nix/expr/eval-error.hh"))
class Abort(EvalError):
    """nix::Abort - ``builtins.abort``."""


@throws("huggorm::MissingAttribute", Local("huggorm_decl/cpp/eval_errors.hpp"))
class MissingAttribute(EvalError):
    """:meth:`Value.get` of a name the set does not hold.

    Nix's own words, ``attribute '...' missing``, and its suggestions.
    Nix raises a plain :exc:`EvalError` for ``{ }.x``; this class is how a
    caller of :meth:`get` tells a missing name from a failure of the
    evaluation."""


@throws("huggorm::ListIndex", Local("huggorm_decl/cpp/eval_errors.hpp"))
class ListIndex(EvalError):
    """:meth:`Value.at` of an index the list does not hold."""


@throws("nix::Interrupted", Local("nix/util/signals.hh"))
class Interrupted(BaseException):
    """nix::Interrupted - a call cancelled at Nix's next checkInterrupt.

    A BaseException, as :exc:`asyncio.CancelledError` is, so an ``except
    Exception`` does not swallow a cancellation. Not a NixError for the
    same reason, and because upstream agrees: ``nix::Interrupted``
    derives ``BaseError``, not ``Error``. So the ``nix::Error`` catch never
    matched it, and a cancelled call raised a bare RuntimeError."""

    _wire_fields = (("message", str), ("colored", str))

    def __init__(self, message: str, colored: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.colored = message if colored is None else colored

    @property
    def code(self) -> str:
        """The label this error's class travels under, as NixError's."""
        return type(self).__name__

    def to_dict(self) -> dict[str, str]:
        """This error as its declared parts, as NixError's."""
        parts = {name: str(getattr(self, name)) for name, _ in self._wire_fields}
        return {"code": self.code, **parts}


@throws("nlohmann::json::exception", Local("nlohmann/json.hpp"))
class JSONError(Exception):
    """nlohmann::json::exception - text that is no JSON, before Nix reads any field of it.

    Not a NixError, because upstream's class is not a ``nix::Error``: Nix
    calls ``nlohmann::json::parse`` and lets its exception through, and only
    a field it reads after the parse raises a ``nix::Error``. Without this
    class the parse error raised a bare RuntimeError."""

    _wire_fields = (("message", str), ("colored", str))

    def __init__(self, message: str, colored: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.colored = message if colored is None else colored

    @property
    def code(self) -> str:
        """The label this error's class travels under, as NixError's."""
        return type(self).__name__

    def to_dict(self) -> dict[str, str]:
        """This error as its declared parts, as NixError's."""
        parts = {name: str(getattr(self, name)) for name, _ in self._wire_fields}
        return {"code": self.code, **parts}


class BuildError(NixError):
    """nix::BuildError - a build that did not produce its outputs.

    Two things at once in C++, and that is upstream's own design:
    ``nix::BuildError`` inherits ``nix::Error`` and is throwable, AND it
    is the failure arm of ``BuildResult``'s variant. So the same class
    is what ``buildPaths`` throws and what ``buildPathsWithResults``
    RETURNS.

    No ``@throws``, which means no catch clause, which means :meth:`build_paths`
    still raises a plain NixError today. That is deliberate: adding a
    catch here would change what an existing method raises, and this
    task is about the method that does not raise at all (nixidae/nixidae#608).
    The class exists so a RESULT can carry one.

    Carries two parts more than a NixError. :attr:`status` says which of
    the twelve failure words this is - a :class:`BuildFailureStatus` member,
    typed as :class:`str` because a StrEnum member IS one and this module
    cannot import the vocabulary. :attr:`is_non_deterministic` is upstream's
    own hedge: False does not mean the build IS deterministic, only
    that nothing here saw evidence otherwise.
    """

    _wire_fields = (("message", str), ("colored", str), ("status", str), ("is_non_deterministic", bool))

    def __init__(
        self, message: str, colored: str | None = None, status: str = "misc-failure", is_non_deterministic: bool = False
    ) -> None:
        super().__init__(message, colored)
        self.status = status
        self.is_non_deterministic = is_non_deterministic
