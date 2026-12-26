"""
Gates over the DECLARATION reader and the emitters that read a tree.

Nothing here builds or imports a binding. What it drives is the half
of the build that turns a declaration into a document, on declarations
written for the test - so it can state a case the real corpus does not
have, and does not have to invent one there.

A version branch is that case. `read.py` imports every declaration so
Python resolves `if NIX_VERSION >= ...`, and the errors emitter parsed
the file a second time and saw neither arm (nixidae/nixidae#610). No declaration
in this repo branches today, so nothing real can hold the fix.
"""

import ast
import pathlib
import re
from typing import Any

import pytest

from huggorm_decl import PRELUDE
from huggorm_dsl.declare import STRINGS, Caster

BRANCHED = '''"""Two exception classes, one behind a version."""

from huggorm_dsl.declare import Local, NIX_VERSION, throws


@throws("nix::Error", Local("nix/util/error.hh"))
class NixError(Exception):
    """The base every other one derives from."""


if NIX_VERSION >= (2, 0):

    @throws("nix::Here", Local("nix/util/error.hh"))
    class Here(NixError):
        """The arm this build has - the version is long past."""

else:

    @throws("nix::Gone", Local("nix/util/error.hh"))
    class Gone(NixError):
        """The arm it does not have."""
'''

# The same hierarchy with nothing to resolve. Written out rather than
# derived from the one above: the two differ in exactly the thing
# under test, and computing one from the other would hide it.
FLAT = '''"""Two exception classes, neither behind a version."""

from huggorm_dsl.declare import Local, throws


@throws("nix::Error", Local("nix/util/error.hh"))
class NixError(Exception):
    """The base every other one derives from."""


@throws("nix::Here", Local("nix/util/error.hh"))
class Here(NixError):
    """Beside it, not under an `if`."""
'''


def _errors(mod: Any, ir: Any) -> Any:
    """The errors model of one declaration read on its own."""
    return ir.Errors.of("pkg.errors", mod.errors, ir.Resolver.of(mod))


def _declaration(tmp_path: pathlib.Path, source: str) -> str:
    """One declaration on disk, as a path its reader can open.

    A fresh directory per call. `read.load` caches an imported
    declaration by PATH, so two tests writing different text to one
    name would read the first one twice."""
    out = tmp_path / "errs.py"
    out.write_text(source)
    return str(out)


def test_a_version_branch_is_resolved_before_an_emitter_sees_it(tmp_path: pathlib.Path) -> None:
    """The class the import kept reaches every output; the other
    reaches none.

    Three outputs come off an exception declaration - the model's
    error entries, the translator's catch chain, and the emitted
    module - and all three must agree on what a branch means. A
    reader of the top level misses a branched class, and a copy of
    the whole document emits both the class and the `if` around it.

    So `Gone` must be absent from all three and `Here` present in all
    three. Asserting only one direction would pass on an emitter that
    kept everything."""
    from huggorm_dsl.read import read, resolved
    from huggorm_gen import ir
    from huggorm_gen.cppgen import pyerrors

    path = _declaration(tmp_path, BRANCHED)
    tree = resolved(path)

    errors = _errors(read(path), ir)
    assert sorted(errors.classes) == ["Here", "NixError"]
    # ...and it inherits, which is the half only the IMPORT knows.
    assert errors.classes["Here"].bases == ("NixError",)

    chain = "\n".join(pyerrors.chain(errors, "raise_as"))
    assert "nix::Here" in chain
    assert "nix::Gone" not in chain
    # Most-derived first, or the base swallows the subclass.
    assert chain.index("nix::Here") < chain.index("nix::Error")

    emitted = pyerrors.module(tree, "emitted")
    assert "class Here" in emitted
    assert "Gone" not in emitted


READERLESS = """
from huggorm_dsl.declare import Local, Map, Opt, Vec, I64, throws


@throws("nix::Error", Local("nix/util/error.hh"))
class NixError(Exception):
    _wire_fields = (("message", str), ("colored", str), ("code", I64))


@throws("nix::Read", Local("nix/util/error.hh"))
class Read(NixError):
    reader = "huggorm::error_info"
"""


def test_a_part_beyond_the_message_needs_a_reader(tmp_path: pathlib.Path) -> None:
    """A catch with a part and no reader calls the constructor short,
    and `raise_as` turns that refusal into a RuntimeError in silence.

    So the reader refuses it, and the shipped declaration, whose
    classes name a reader, gets one argument per extra part, typed by
    the part's C++ type."""
    from huggorm_dsl.read import DeclarationError, read
    from huggorm_gen.cppgen import pyerrors
    from huggorm_gen.cppgen.generate import declared_model

    path = _declaration(tmp_path, READERLESS)
    with pytest.raises(DeclarationError, match="NixError: `_wire_fields`"):
        read(path)

    chain = "\n".join(pyerrors.chain(declared_model().errors, "raise_as"))
    assert (
        '"ThrownError", e, huggorm::error_info<huggorm::ErrorInfo>, huggorm::error_info<huggorm::NativeError>);'
    ) in chain


def test_the_emitted_module_keeps_no_trace_of_the_branch(tmp_path: pathlib.Path) -> None:
    """Three things must not survive into the emitted exception module.

    The `if` itself, because the arm is chosen at build time and a
    condition left in the output would have to be evaluated again by
    something that cannot answer it.

    The `cxx` line, which names C++ no Python caller can act on. It
    was stripped from a top-level class and not from a branched one,
    because the strip walked the top level only.

    And the import of the declaration LANGUAGE. A branch has to spell
    `NIX_VERSION` to be written at all, and once the arm is chosen
    that name is unreferenced - so carrying the import would make the
    emitted package depend on a build-time one, and would fail
    `test_no_unused_imports` besides."""
    from huggorm_dsl.read import resolved
    from huggorm_gen.cppgen import pyerrors

    emitted = pyerrors.module(resolved(_declaration(tmp_path, BRANCHED)), "emitted")
    tree = ast.parse(emitted)
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.If)]
    assert "cxx" not in emitted
    assert "huggorm_dsl" not in emitted
    assert not [n for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)]


def test_the_errors_emitter_refuses_a_tree_nothing_resolved(tmp_path: pathlib.Path) -> None:
    """A raw parse is the wrong tree, and saying so is the gate.

    This is what catches a caller reverting to `Corpus.tree`, and
    nothing else can: for a declaration that does not branch the two
    trees are identical, and no declaration in this repo branches.
    So the emitter refuses the shape a raw parse has and a resolved
    one cannot - a surviving `ast.If`."""
    from huggorm_dsl.read import DeclarationError
    from huggorm_gen.cppgen import pyerrors

    path = _declaration(tmp_path, BRANCHED)
    raw = ast.parse(pathlib.Path(path).read_text())
    with pytest.raises(DeclarationError, match="version branch"):
        pyerrors.module(raw, "emitted")


def test_a_declaration_that_does_not_branch_reads_the_same_either_way(tmp_path: pathlib.Path) -> None:
    """Resolving costs nothing where there is nothing to resolve.

    The claim the fix rests on: `read.resolved` is a raw parse for
    every declaration in this repo, so pointing the emitter at it
    changed no output. Measured rather than assumed, because "it
    should be a no-op" is exactly the kind of claim that is wrong."""
    from huggorm_dsl.read import resolved
    from huggorm_gen.cppgen import pyerrors

    path = _declaration(tmp_path, FLAT)
    raw = ast.parse(FLAT)
    assert pyerrors.module(resolved(path), "emitted") == pyerrors.module(raw, "emitted")


# A bound class with one accessor written as an ATTRIBUTE. The word is
# Python's own and the reader keeps it (`Method.prop`); no emitter
# honours it. Written here because no declaration in the corpus uses
# it, which is how the emitter path behind it went unread from the day
# it was written until it was deleted (nixidae/nixidae#612).
ATTRIBUTE = '''"""One bound class whose accessor is a @property."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    @property
    def base16(self) -> Str:
        """The digest as lowercase hex."""
        Cxx("""
return self.to_string(nix::HashFormat::Base16, /*includeAlgo=*/false);
        """)
'''


OVERLOADED = '''"""One bound class with an overloaded method."""

from typing import overload

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, I64, Str, binding, header


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    @overload
    def part(self, at: I64) -> Str:
        """By position."""
        Cxx("return self.at(at);")

    @overload
    def part(self, at: Str) -> Str:
        """By name."""
        Cxx("return self.named(at);")

    def part(self, at: Str) -> Str:
        """Either."""
'''


OVERLOADED_FREE = '''"""One free function, overloaded through the module."""

import typing

from huggorm_dsl.declare import Local, Map, Opt, Vec, I64, Str, binds


@typing.overload
@binds("huggorm::part")
def part(at: I64) -> Str:
    """By position."""


@binds("huggorm::part")
def part(at: Str) -> Str:
    """Either."""
'''


@pytest.mark.parametrize(("source", "line"), [(OVERLOADED, 14), (OVERLOADED_FREE, 10)])
def test_an_overload_is_refused(tmp_path: pathlib.Path, source: str, line: int) -> None:
    """Every surface binds one definition per name, so the stub would
    hold duplicate `def`s and the RPC layer one route twice. The
    import answers, so the module spelling is refused as well."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match="part is overloaded") as caught:
        read(_declaration(tmp_path, source))
    assert f":{line}:" in str(caught.value)


def test_the_reader_sees_an_accessor_the_import_kept_as_a_descriptor(tmp_path: pathlib.Path) -> None:
    """A `@property` accessor survives the read, and says it is one.

    A `property` object has no `__code__` and no source, so a reader
    that asks the descriptor rather than its function finds no
    definition, and drops the accessor as if a version branch had.
    Silently.

    Measured on a reader that asked the descriptor, on `PathInfo.registration_time` marked
    `@property`: the accessor was gone from the emitted binding, from
    `_parts`, from `__repr__`, from `__hash__` and from
    `_wire_fields`, and the build's only complaint came from the
    hand-written `_from_parts` body that still named it -
    `pathinfo.cpp:99: 'registration_time' was not declared in this
    scope`. A class whose `_from_parts` the emitter derives would have
    lost the field with no diagnostic at all.

    Both halves are asserted. That the accessor is there, and that it
    still reads as a property - a reader that kept it by forgetting
    what it is would pass the first and fail the class below."""
    from huggorm_dsl.read import read

    path = _declaration(tmp_path, ATTRIBUTE)
    cls = read(path).classes[0]
    assert [m.name for m in cls.methods] == ["base16"]
    assert cls.methods[0].prop


# One record whose `text` crosses as bytes. `{local}` is filled in by
# the test, so the same source reads with and without the marker the
# rule depends on.
WIRE_READ = '''"""One record with a part read through another accessor."""

from huggorm_dsl.declare import (
    Local,
    Map,
    Opt,
    Vec,
    I64, Bytes, Str, binding, local, produced, reads, wire_read, wire_value)


@produced
@binding(threading="pool", blocking=False)
@wire_value()
class Line:
    """A line, for a test that never compiles one."""

    @wire_read("text_bytes")
    def text(self) -> Str:
        """The text."""

    def number(self) -> I64:
        """The line number."""

    {local}
    @reads("text")
    def text_bytes(self) -> Bytes:
        """The bytes of `text`."""
'''


def test_a_part_read_through_another_accessor_is_still_derived(tmp_path: pathlib.Path) -> None:
    """`@wire_read` changes one part's reader, and nothing else.

    The parts stay derived from the accessors, so an accessor added
    later crosses with no list to update. A `wire_value(fields=...)`
    list did the same job and left a new accessor off the wire,
    silently.

    The reader must be `@local`: otherwise it would cross a second
    time as a part of its own. Without the marker, the read refuses."""
    from huggorm_dsl.read import read

    path = _declaration(tmp_path, WIRE_READ.replace("{local}", "@local"))
    cls = read(path).classes[0]
    assert [(f.name, f.read) for f, _ in cls.parts] == [("text", "text_bytes"), ("number", "number")]

    (tmp_path / "unmarked").mkdir()
    path = _declaration(tmp_path / "unmarked", WIRE_READ.replace("    {local}\n", ""))
    with pytest.raises(TypeError, match="must be a @local accessor"):
        _ = read(path).classes[0].parts


def test_a_produced_class_nothing_returns_fails_the_build(tmp_path: pathlib.Path) -> None:
    """A produced class is made by a call that returns it, and the
    build reads those calls off the return types. `Line` is produced
    and nothing here returns one, so it has no way in at all. The real
    set is the control: every produced class in it has a call."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen.generate import declared_model

    mod = read(_declaration(tmp_path, WIRE_READ.replace("{local}", "@local")))
    unit = ir.ModuleModel.of(mod, "")
    with pytest.raises(TypeError, match=r"^Line: declared @produced"):
        ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))

    model = declared_model()
    assert model.producers["PathInfo"] == (
        "LayeredStore.query_path_info",
        "NarInfo.path_info",
        "Store.add_to_store_slow",
        "Store.query_path_info",
        "Store.read_path_info_wire",
    )
    # A dict's value is made too: on 2.35 this is the only call that
    # makes an UnkeyedRealisation (nixidae/nixidae#698).
    built = next(m for m in model.classes["BuildSuccess"].bound if m.name == "built_outputs")
    returns = built.returns
    assert returns is not None and returns.origin is ir.Origin.DICT
    assert "BuildSuccess.built_outputs" in model.producers[returns.leaf.name]


# One bound class that declares a dunder the emitters carry and one
# they do not.
CALLABLE = '''"""One bound class that declares two dunders."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, I64, Str, binding, header


@header(Local("nix/expr/value.hh"))
@binding(cxx="nix::Value", threading="affine", blocking=True)
class Callable:
    """A value, for a test that never compiles one."""

    def __call__(self, arg: Str) -> Str:
        """Apply this to one argument."""
        Cxx("return arg;")

    def __len__(self) -> I64:
        """No emitter carries this one."""
        Cxx("return 0;")
'''


def test_an_undeclarable_dunder_is_refused_rather_than_dropped(tmp_path: pathlib.Path) -> None:
    """A dunder the emitters are not taught gets an answer.

    Without the refusal, the class-body loop would keep the names
    that are not `__`-prefixed and skip the rest, so a declared dunder
    would reach no binding, no stub line and no rpc, with no
    diagnostic anywhere - and a skip is indistinguishable from an
    absence, which is this repo's named failure mode (nixidae/nixidae#625).

    `__call__` IS taught, so the refusal names `__len__` alone, at
    its line."""
    from huggorm_dsl.read import DeclarationError, read

    path = _declaration(tmp_path, CALLABLE)
    with pytest.raises(DeclarationError, match="nixidae/nixidae#625") as caught:
        read(path)
    assert ":15:" in str(caught.value)
    assert "Callable.__len__" in str(caught.value)
    assert "Callable.__call__" not in str(caught.value)


DERIVED = '''"""One bound class that names a base."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, binding, header


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool")
class Base:
    """A base."""


@header(Local("nix/store/local-store.hh"))
@binding(cxx="nix::LocalStore", threading="pool")
class Leaf(Base):
    """No emitter carries a hierarchy, so this is refused."""
'''


def test_a_bound_base_is_refused_rather_than_dropped(tmp_path: pathlib.Path) -> None:
    """No emitter carries a class hierarchy, so a base would be
    dropped in silence; the reader refuses it at its line
    (nixidae/nixidae#597)."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match="nixidae/nixidae#597") as caught:
        read(_declaration(tmp_path, DERIVED))
    assert "Leaf" in str(caught.value)


DEFAULTED = '''"""One function whose default every surface writes as source."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Str, needs


@needs(Local("nix/store/store-api.hh"))
def probe(x: Str = DEFAULT) -> Str:
    """A probe."""
'''


@pytest.mark.parametrize(
    ("default", "why"),
    [
        ("[]", "mutable default"),
        ('float("inf")', "not a literal"),
    ],
)
def test_a_default_no_surface_can_write_is_refused(tmp_path: pathlib.Path, default: str, why: str) -> None:
    """Every surface writes a default as source. `[]` would be one
    shared list per surface, and `inf` is a NameError where it lands."""
    from huggorm_dsl.read import DeclarationError, read

    source = DEFAULTED.replace("DEFAULT", default)
    with pytest.raises(DeclarationError, match=why):
        read(_declaration(tmp_path, source))


def test_a_literal_default_is_read(tmp_path: pathlib.Path) -> None:
    """The negative control: a literal default reads back."""
    from huggorm_dsl.read import read

    module = read(_declaration(tmp_path, DEFAULTED.replace("DEFAULT", '"x"')))
    assert module.functions[0].params[0].default == "x"


def test_a_taught_dunder_reads_as_a_method(tmp_path: pathlib.Path) -> None:
    """`__call__` is an ordinary method to every emitter."""
    from huggorm_dsl.read import read

    path = _declaration(tmp_path, CALLABLE.split("    def __len__")[0])
    names = [m.name for m in read(path).classes[0].methods]
    assert names == ["__call__"]


# One declaration with an `async def` in each of the three places it
# can sit: a method, a decorated free function, and an undecorated
# helper. The answers differ, which is the point (nixidae/nixidae#625).
#
# ONE async at a time, and the three tests below each turn on the one
# they are about. Written with all three async first, and that gate
# was weak: the class test's `match="async def"` was satisfied by the
# FREE function's refusal, so it passed with the class refusal
# removed and failed on a later assertion instead.
ASYNCS = '''"""One declaration written with async defs."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header, threading


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    def base16(self) -> Str:
        """The digest as lowercase hex."""
        Cxx("return std::string();")


@threading("pool")
def free_one(text: Str) -> Str:
    """Decorated, so it was meant to be a binding."""
    Cxx("return text;")


async def helper() -> None:
    """Undecorated, so the declaration wrote it for itself."""
'''

# The one edit each test makes, so no fixture carries two asyncs.
AS_METHOD = ("    def base16", "    async def base16")
AS_FREE = ("\ndef free_one", "\nasync def free_one")


def test_an_async_def_says_why_it_is_refused(tmp_path: pathlib.Path) -> None:
    """`async def` in a declaration names its own cause.

    The refusal is at the loop that drops it, so it can say what a
    declaration is: a description of a C++ binding, where the async
    form is DERIVED from `@binding(threading=...)` and `@blocks`. A
    refusal from anywhere else does not say "async", and sends a
    reader to the wrong place."""
    from huggorm_dsl.read import DeclarationError, read

    source = ASYNCS.replace(*AS_METHOD)
    with pytest.raises(DeclarationError, match="async def") as caught:
        read(_declaration(tmp_path, source))
    assert "Digest.base16" in str(caught.value)


def test_a_free_async_function_is_refused_too(tmp_path: pathlib.Path) -> None:
    """The module-level loop drops one the same way.

    A second loop, so a second refusal - and the class one cannot
    stand in for it, because a declaration may have free functions
    and no class at all."""
    from huggorm_dsl.read import DeclarationError, read

    source = ASYNCS.replace(*AS_FREE)
    with pytest.raises(DeclarationError, match="async def") as caught:
        read(_declaration(tmp_path, source))
    assert "free_one" in str(caught.value)


def test_an_undecorated_async_helper_reaches_nothing(tmp_path: pathlib.Path) -> None:
    """An UNDECORATED def at module level reaches no output, so the
    contents check refuses it for that cause.

    The cause it is refused for is the point. Without
    `ast.AsyncFunctionDef` in `DEFINITIONS`, the reader finds no node
    for an `async def` and refuses it for that, and the two tests
    above fail on the message rather than on the raise."""
    from huggorm_dsl.read import DeclarationError, read

    # ASYNCS as written: only the helper is async.
    with pytest.raises(DeclarationError, match="reaches no output") as caught:
        read(_declaration(tmp_path, ASYNCS))
    assert "helper (function)" in str(caught.value)


# One bound class, and one stray name the reader puts nowhere.
STRAY = '''"""One bound class beside something that is not a declaration."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    def base16(self) -> Str:
        """The digest as lowercase hex."""
        Cxx("return std::string();")
{inner}
{outer}'''


@pytest.mark.parametrize(
    ("inner", "outer", "refusal"),
    [
        ("", "LIMIT = 3\n", "LIMIT (int) reaches no output"),
        ("", "def helper() -> None:\n    pass\n", "helper (function) reaches"),
        ("    limit = 3\n", "", "Digest.limit (int) reaches no output"),
    ],
)
def test_a_name_the_reader_puts_nowhere_is_refused(
    tmp_path: pathlib.Path, inner: str, outer: str, refusal: str
) -> None:
    """The import holds every name the build has. A name the reader
    keeps nothing for reads as one nobody wrote, so it is refused
    (nixidae/nixidae#689). The class attribute was dropped in silence: the
    class loop reads only `def`s."""
    from huggorm_dsl.read import DeclarationError, read

    source = STRAY.format(inner=inner, outer=outer)
    with pytest.raises(DeclarationError, match=re.escape(refusal)):
        read(_declaration(tmp_path, source))


# One value carrying both 64-bit widths. Written here because the
# corpus has each width but never both on one class, and the fact
# under test is the DIFFERENCE between them (nixidae/nixidae#616).
WIDTHS = '''"""One value that carries both 64-bit widths."""

from huggorm_dsl.declare import (
    Local,
    Map,
    Opt,
    Vec,
    I64,
    U64,
    Cxx,
    binding,
    header,
    wire_value,
)


@header(Local("nix/store/path-info.hh"))
@binding(cxx="nix::Sizes", threading="pool", blocking=False)
@wire_value()
class Sizes:
    """Two numbers, one of each width."""

    def total(self) -> U64:
        """How many bytes there are."""
        Cxx("return self.total;")

    def when(self) -> I64:
        """When it happened, as a Unix time."""
        Cxx("return self.when;")
'''

# The same width inside a CONTAINER. The uint64_t is the map VALUE's,
# so a reader that took the leaf's width for the whole type would call
# the dict a uint.
HELD = '''"""One value whose field is a container of a width."""

from huggorm_dsl.declare import Local, Map, Opt, Str, Vec, U64, Cxx, binding, header, wire_value


@header(Local("nix/store/path-info.hh"))
@binding(cxx="nix::Sizes", threading="pool", blocking=False)
@wire_value()
class Sizes:
    """One number per name."""

    def by_name(self) -> Map[Str, U64]:
        """How many bytes each one holds."""
        Cxx("return self.by_name;")
'''

# A PROXY whose method takes the unsigned width. A proxy is reached
# through a service, so this parameter is a message field - and the
# model has one type for it, read as a Python annotation by the
# stubs and as a wire type by the schema.
TAKES = '''"""One proxy whose method takes a width."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, U64, Bint, Cxx, binding, header


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Sizes", threading="pool", blocking=True)
class Sizes:
    """A thing a caller keeps a handle on."""

    def fits(self, limit: U64) -> Bint:
        """Whether it fits under the limit."""
        Cxx("return self.fits(limit);")
'''


def test_a_field_says_which_64_bit_integer_it_is(tmp_path: pathlib.Path) -> None:
    """`U64` crosses as `uint` and `I64` as `int`, and Python sees
    `int` for both.

    One proto type carried every integer before this, and it was
    `sint64` - which holds every int64_t and half of a uint64_t. The
    half it does not hold is not hypothetical: upstream spells "no
    limit" as the largest uint64_t, so `GCOptions()` - the DEFAULT -
    could not cross an RPC at all:

        ValueError: Value out of range: 18446744073709551615

    The width was already in the declaration, in the C++ spelling the
    alias carries. `Type.wire` threw it away.

    Both halves are asserted. The wire tells the two apart, and the
    model's Python spelling does NOT - a caller holds an `int`
    either way, and a stub that said `uint` would name a type Python
    does not have."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    module = read(_declaration(tmp_path, WIDTHS))
    cls = module.classes[0]
    assert [(f.name, m.ret.wire) for f, m in cls.parts if m.ret is not None] == [("total", "uint"), ("when", "int")]

    typed = ir.ClassModel.of(cls, "pkg", "mod", ir.Resolver.of(module))
    assert [(f.name, f.type.scalar) for f in typed.wire_fields] == [("total", "uint"), ("when", "int")]
    assert [(m.name, m.return_spelling) for m in typed.methods] == [("total", "int"), ("when", "int")]


def test_a_container_of_a_width_is_refused_rather_than_guessed(tmp_path: pathlib.Path) -> None:
    """`dict[str, U64]` has no wire spelling, and says so.

    The uint64_t on this field is what the dict HOLDS. Naming the
    dict `uint` would be wrong and calling it a
    plain `dict[str, int]` would lose the top half of every value in
    it - so it refuses, which is the only one of the three that
    cannot be silently wrong.

    No declaration writes one today. That is why it is written here:
    the branch would otherwise be unread."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    module = read(_declaration(tmp_path, HELD))
    # Refused where the wire spelling is rendered, which is the model.
    with pytest.raises(TypeError, match="nixidae/nixidae#616"):
        ir.ClassModel.of(module.classes[0], "pkg", "mod", ir.Resolver.of(module))


def test_a_service_parameter_says_which_64_bit_integer_it_is(tmp_path: pathlib.Path) -> None:
    """A proxy method may take a `U64`, and its `Wire` says `uint`.

    It was refused: a parameter was one string read both as a Python
    annotation and as a wire type, so `int` could not be right for
    both. The typed model carries the width on the leaf, so the call
    spec names `uint` while the Python surface still says `int`."""
    from huggorm_dsl.declare import Crossing
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.pygen.emitter import _spec

    module = read(_declaration(tmp_path, TAKES))
    cls = module.classes[0]
    assert cls.decl.wire is Crossing.PROXY, "a plain @binding is a proxy"
    typed = ir.ClassModel.of(cls, "pkg", "mod", ir.Resolver.of(module))
    limit = typed.method("fits").params[0].type
    assert (limit.spelling, limit.scalar) == ("int", "uint")

    fits = typed.method("fits")
    spec = _spec(0, fits.name, fits.params, fits.returns)
    assert spec.args[0].type.name == "uint"


def test_the_model_refuses_an_accessor_declared_as_an_attribute(tmp_path: pathlib.Path) -> None:
    """`@property` is refused, because a binding alone cannot honour it.

    Three other outputs read an accessor as a CALL: the emitted
    `_parts`, `__repr__` and `__hash__` write `h.attr(name)()`, the
    stub writes `def name(self)`, and the wire reads the parts the way
    `_parts` sends them. A `def_prop_ro` here would make this file the
    only one that agreed with the declaration.

    The refusal replaced an `_accessor` function that emitted exactly
    that, and that no declaration had ever reached - which is why its
    two-row table of optional return spellings was never seen to be
    wrong (nixidae/nixidae#612).

    The model refuses it, so no surface is built from it first
    (nixidae/nixidae#676)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    module = read(_declaration(tmp_path, ATTRIBUTE))
    with pytest.raises(TypeError, match="ATTRIBUTE"):
        ir.ModuleModel.of(module, "")


TAGGED = '''"""A tagged union, and an accessor declared against it."""

from huggorm_dsl.declare import (
    Local,
    Map, Opt, Vec, I64, Str, binding, fills, guard, header, names, tagged)


@header(Local("nix/expr/value.hh"))
@tagged("get()", "type<true>()", int="nix::nInt", list="nix::nList")
@binding(cxx="nix::Value", threading="pool", blocking=False)
class Held:
    """A union, for a test that never compiles one."""


@header(Local("nix/expr/value.hh"))
@binding(cxx="nix::Value", threading="pool", blocking=False)
class Bare:
    """The same, with no @tagged to check against."""


@header(Local("nix/expr/eval.hh"))
@binding(cxx="nix::EvalState", threading="pool", blocking=False)
class State:
    """The owner of every method under test."""

{method}
'''


@pytest.mark.parametrize(
    ("method", "refusal"),
    [
        ('    @guard("int")\n    def integer(self) -> I64:\n        """."""', "needs @tagged"),
        ('    @names\n    def kind(self) -> Str:\n        """."""', "needs @tagged"),
        ('    @fills("make", "list")\n    def append(self) -> None:\n        """."""', "@fills needs a target"),
        ('    @fills("make", "list")\n    def append(self, to: Bare) -> None:\n        """."""', "carry @tagged"),
        ('    @fills("make", "set")\n    def append(self, to: Held) -> None:\n        """."""', "names no arm"),
    ],
)
def test_the_model_refuses_an_arm_it_cannot_check(tmp_path: pathlib.Path, method: str, refusal: str) -> None:
    """A union accessor whose arm test cannot be written is refused by
    the MODEL, not by the C++ emitter.

    Refused only at emission, it reached the stubs and the Python
    surfaces first, built from a model the binding later rejected
    (nixidae/nixidae#676)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    module = read(_declaration(tmp_path, TAGGED.format(method=method)))
    with pytest.raises(ValueError, match=refusal):
        ir.ModuleModel.of(module, "")


@pytest.mark.parametrize(
    ("marker", "said"),
    [
        ("wire_value", {"compare": "cpp"}),
        ("binding", {"holder": "shared"}),
    ],
)
def test_a_marker_refuses_a_word_outside_its_set(marker: str, said: dict[str, str]) -> None:
    """`compare` and `holder` each take one word from a fixed set.

    A misspelt `compare` that reached the model would compare the parts
    in Python instead of calling the C++ `==`, and nothing would say so
    (nixidae/nixidae#959)."""
    from huggorm_dsl import declare

    with pytest.raises(ValueError, match=repr(next(iter(said.values())))):
        getattr(declare, marker)(**said)


SPELLS = '''"""A body that spells a vocabulary nothing declares."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, binding, header, spells


@header(Local("nix/expr/eval.hh"))
@binding(cxx="nix::EvalState", threading="pool", blocking=False)
class State:
    """The owner of the method under test."""

    @spells("Nowhere")
    def fail(self) -> None:
        """."""
'''


VOCABULARY = '''"""A vocabulary with something in it that is not a word."""

from enum import StrEnum

from huggorm_dsl.declare import Local, Map, Opt, Vec, words


@words()
class Mode(StrEnum):
    """One word, and one thing that is not."""

    FAST = "fast"
    """Quickly."""

    {extra}
'''


@pytest.mark.parametrize(
    "extra",
    [
        "def slow(self) -> str:\n        return 'slow'",
        "SLOW: str",
        '"""A docstring under no word."""',
    ],
)
def test_a_vocabulary_refuses_what_is_not_a_word(tmp_path: pathlib.Path, extra: str) -> None:
    """A vocabulary body is words and their docstrings. The reader read
    those and skipped the rest, so a stage emitting the words from the
    model would have dropped anything else without a word."""
    from huggorm_dsl.read import DeclarationError, read

    source = VOCABULARY.format(extra=extra)
    with pytest.raises(DeclarationError, match="nothing else"):
        _ = read(_declaration(tmp_path, source)).classes


def test_the_model_refuses_a_spelling_of_no_vocabulary(tmp_path: pathlib.Path) -> None:
    """`@spells` must name an enum-backed vocabulary the declaration
    sees, and the model checks it before any surface is built
    (nixidae/nixidae#676)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    module = read(_declaration(tmp_path, SPELLS))
    with pytest.raises(TypeError, match="Nowhere"):
        ir.ModuleModel.of(module, "")


SHAPE = '''"""A wire value whose shape cannot round-trip."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header, wire_value


@header(Local("nix/store/path.hh"))
@binding(cxx="nix::Signature", threading="pool", blocking=False)
@wire_value(text="{text}")
class Signed:
    """A value, for a test that never compiles one."""

    def __init__(self, name: Str) -> None:
        """."""
        Cxx("new (self) nix::Signature{{name, {{}}}};")

    def name(self) -> Str:
        """."""
{extra}'''


@pytest.mark.parametrize(
    ("text", "extra", "refusal"),
    [
        ("nothing", "", "names no accessor"),
        ("name", '    def sig(self) -> Str:\n        """."""\n', "@local"),
        (
            "name",
            "    @staticmethod\n    def _from_parts() -> Signed:\n"
            '        """."""\n'
            '        Cxx("return nix::Signature{name, {}};")\n',
            "beside a constructing `__init__`",
        ),
    ],
)
def test_the_model_refuses_a_value_that_cannot_round_trip(
    tmp_path: pathlib.Path, text: str, extra: str, refusal: str
) -> None:
    """A `text=` that names no accessor, and a constructor that does not
    take every wire field, are refused by the model (nixidae/nixidae#676).
    So is a `_from_parts` body on a value its constructor rebuilds: the
    emitter binds the class itself, and the body is never emitted."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    source = SHAPE.format(text=text, extra=extra)
    module = read(_declaration(tmp_path, source))
    with pytest.raises(TypeError, match=refusal):
        ir.ModuleModel.of(module, "")


HELD_ELSEWHERE = '''"""A record part read through a member another type holds."""

from huggorm_dsl.declare import (
    Local,
    Map,
    Opt,
    Vec,
    Str, binding, header, local, produced, reads, wire_read, wire_value)


@produced
@binding(threading="pool", blocking=False)
@wire_value()
class Collected:
    """Collected paths, for a test that never compiles one."""

    @wire_read("held")
    def paths(self) -> Vec[Str]:
        """The paths."""

    @local
    @reads("paths", collection="nix::StringSet")
    def held(self) -> Vec[Str]:
        """The same paths, as the member holds them."""


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """What makes one."""

    def collect(self) -> Collected:
        """."""
'''


def test_a_part_read_elsewhere_is_rebuilt_from_its_own_parameter(tmp_path: pathlib.Path) -> None:
    """`_from_parts` takes one parameter per part, named after the
    part. A part read through another accessor is converted back from
    THAT parameter, not from the accessor's name, which names nothing
    inside the lambda. No corpus class has such a part with a
    member collection, so only this test reaches the branch."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    unit = ir.ModuleModel.of(read(_declaration(tmp_path, HELD_ELSEWHERE)), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    text = nbemit.Emitter(model, unit).bind_function(unit.classes[0])
    assert "as_set<nix::StringSet>(paths)" in text, text
    assert "as_set<nix::StringSet>(held)" not in text, text


def _corpus_dir(tmp_path: pathlib.Path) -> pathlib.Path:
    """A directory shaped like `decl/`: two declarations and two
    things that are not one.

    The README and the `__pycache__` are the point of the second
    pair. The census globs `*.py`, so neither needs a rule of its
    own - and a census that grew an exclusion list would be a second
    statement of what a declaration is."""
    (tmp_path / "a.py").write_text("")
    (tmp_path / "b.py").write_text("")
    (tmp_path / "README.md").write_text("")
    (tmp_path / "__pycache__").mkdir()
    return tmp_path


def test_a_declaration_in_no_list_fails_the_build(tmp_path: pathlib.Path) -> None:
    """A file nobody lists is an error, not a silence.

    `decl/gc.py` was written, was well-formed, imported, parsed and
    emitted nothing at all: `nix build bindings-src` succeeded and
    wrote no `gc.cpp`, because the name was not in `NANOBIND`
    (nixidae/nixidae#611). The failure looked exactly like a declaration with
    no classes in it.

    Third silent drop in three tasks, after a version-branched class
    (073) and a `@property` accessor (075). The pattern is that an
    emitter SKIPS what it does not recognise, and a skip reads as an
    absence."""
    from huggorm_decl import census

    root = _corpus_dir(tmp_path)
    census(root, (("ONE", ("a.py",)), ("TWO", ("b.py",))))

    with pytest.raises(TypeError, match="in no list"):
        census(root, (("ONE", ("a.py",)),))


def test_a_list_naming_a_deleted_declaration_fails_the_build(tmp_path: pathlib.Path) -> None:
    """The other direction, and a different mistake.

    A file nobody listed emits nothing. A name with no file behind it
    is a reader opening a path that is not there, which fails later
    and says less. Both are the lists and the directory disagreeing,
    and a message that said only that would not say what to do."""
    from huggorm_decl import census

    root = _corpus_dir(tmp_path)
    with pytest.raises(TypeError, match="listed and not on disk"):
        census(root, (("ONE", ("a.py", "b.py", "gone.py")),))


def test_a_declaration_in_two_lists_fails_the_build(tmp_path: pathlib.Path) -> None:
    """One document, one group.

    The groups say how the BUILD treats a declaration - a compiled
    module, a plain-Python vocabulary, the error hierarchy, or
    nothing at all. A file in two of them is two answers to one
    question, and the census counts every name once, so without this
    a duplicate would make the totals agree by accident."""
    from huggorm_decl import census

    root = _corpus_dir(tmp_path)
    with pytest.raises(TypeError, match="in both ONE and TWO"):
        census(root, (("ONE", ("a.py", "b.py")), ("TWO", ("b.py",))))


def test_the_real_declaration_set_agrees_with_its_directory() -> None:
    """The corpus this build reads passes its own census.

    Through the same call the build makes, so a disagreement in
    `decl/` fails here as well as there. It says nothing about
    whether that call is still in `corpus()`; the test below is what
    says that."""
    import huggorm_decl

    huggorm_decl.corpus()


def test_the_census_runs_when_the_corpus_is_built(monkeypatch: pytest.MonkeyPatch) -> None:
    """`corpus()` calls the census, and this notices when it stops.

    The three tests above drive a temporary directory. They prove the
    function and say nothing about the one line that reaches it, so
    deleting that line would leave every one of them passing - which
    is the same shape as the bug this whole task is about: a thing
    that stopped happening and said nothing.

    `cache_clear` twice, and both matter. `corpus()` is
    `functools.cache`d, so without the first the census may already
    have run in an earlier test and this would call nothing; without
    the second, every later test gets a corpus built while the stub
    was in place."""
    import huggorm_decl

    ran = []
    monkeypatch.setattr(huggorm_decl, "census", lambda *args: ran.append(args))
    huggorm_decl.corpus.cache_clear()
    try:
        huggorm_decl.corpus()
    finally:
        huggorm_decl.corpus.cache_clear()
    assert ran, "corpus() no longer runs the census"


# A marker decorator over a `@property`.
UNIMPORTABLE = '''"""One accessor with a marker over a @property."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header, instant


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    @instant
    @property
    def base16(self) -> Str:
        """The digest as lowercase hex."""
        Cxx("return self.to_string();")
'''

# One accessor written as a @staticmethod, which no emitter has a
# word for. Its parameter is the point: a bound method is read by
# skipping the first one.
STATIC = '''"""One accessor written as a @staticmethod."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    @staticmethod
    def of(text: Str) -> Str:
        """The digest of some text."""
        Cxx("return nix::hashString(text);")
'''


PLAIN = STATIC.replace("    @staticmethod\n    def of(text", "    def of(self, text")


@pytest.mark.parametrize(
    ("tail", "line"),
    [
        ("    of = None\n", 11),
        ("\n    def of(self, text: Str) -> Str:\n        ...\n", 11),
        ("\nDigest = None\n", 8),
    ],
)
def test_a_definition_the_import_replaced_is_refused(tmp_path: pathlib.Path, tail: str, line: int) -> None:
    """A definition under no `if` that its name no longer holds is
    refused at its line. The reader walks what the import holds, so
    it would drop the definition in silence (nixidae/nixidae#712)."""
    from huggorm_dsl.read import DeclarationError, read

    control = tmp_path / "control"
    control.mkdir()
    assert read(_declaration(control, PLAIN)).classes[0].methods

    with pytest.raises(DeclarationError, match="under no `if`") as caught:
        read(_declaration(tmp_path, PLAIN + tail))
    assert f":{line}:" in str(caught.value)


@pytest.mark.parametrize(
    "line",
    [
        "import os",
        "from os import path",
        "from . import sibling",
    ],
)
def test_a_declaration_imports_only_from_the_allowed_modules(tmp_path: pathlib.Path, line: str) -> None:
    """A declaration describes C++ and computes nothing, so it imports
    only the vocabulary, the other declarations, `typing` and `enum`
    (nixidae/nixidae#689)."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match="imports only from"):
        read(_declaration(tmp_path, f"{line}\n"))


SHADOWED = '''"""A store whose import throws a method away."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, binding, header


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

    def kept(self) -> None:
        """Kept."""

    def lost(self) -> None:
        """Lost."""

    lost = kept
'''


def test_a_definition_under_no_branch_must_be_kept(tmp_path: pathlib.Path) -> None:
    """A `def` outside any `if` that the import did not keep is not a
    dead arm. It is a definition the reader would drop in silence
    (nixidae/nixidae#712)."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(
        DeclarationError,
        match=r"lost: .* the import holds "
        r"something else",
    ):
        read(_declaration(tmp_path, SHADOWED))


def test_a_declaration_is_one_guarded_module() -> None:
    """The reader and an importing declaration reach the same module,
    so a declared class is one class (nixidae/nixidae#712), and the import
    guard ran on it whichever came first."""
    import importlib

    from huggorm_decl import corpus
    from huggorm_dsl import read

    loaded = read.load(str(corpus().path("path")))
    assert loaded is importlib.import_module("huggorm_decl.decl.path")
    assert loaded.__builtins__["__import__"] is read._guarded_import


def test_a_declaration_that_will_not_import_is_refused(tmp_path: pathlib.Path) -> None:
    """The import error reaches a reader, with Python's own reason.

    `load` used to answer None here and the reader fell back to the
    tree alone. That reads as a working declaration for every file
    with no `NIX_VERSION` branch in it, which is all of them: the
    same nodes survive either way, so nothing said a word - and
    nothing said it about the files importing from it either
    (nixidae/nixidae#619).

    The cause is carried because it is one line to fix and impossible
    to guess at, and "it did not import" alone would send a reader to
    the wrong file."""
    from huggorm_dsl.read import DeclarationError, read

    path = _declaration(tmp_path, UNRELATED)
    with pytest.raises(DeclarationError, match="does not import"):
        read(path)
    with pytest.raises(DeclarationError, match="NameError"):
        read(path)


# A file that will not import.
UNRELATED = '''"""One accessor naming something that does not exist."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    NOT_A_NAME

    def base16(self) -> Str:
        """The digest as lowercase hex."""
        Cxx("return self.to_string();")
'''


def test_a_refusal_names_the_file_whatever_type_the_path_was(tmp_path: pathlib.Path) -> None:
    """The position is built by concatenation, so the stack holds str.

    `DeclarationError` reads `_READING[-1]` and does `where +=
    f":{line}"`. `_READING` is annotated `list[str]` and nothing
    enforced it, so a `pathlib.Path` pushed onto it raised

        TypeError: unsupported operand type(s) for +=: 'PosixPath'
        and 'str'

    INSIDE the refusal - losing the message it was about to give,
    which is the worst place to fail. Every other function in the
    reader tolerates a Path: `load` does `pathlib.Path(path).stem`.

    Normalised at the one WRITE to the stack rather than at every
    read of it. `read` and `resolved` push through `reading` now
    instead of each hand-rolling the same append/try/finally/pop, so
    there is one place to normalise.

    Perturbation: drop the `str()` in `reading` and this fails with
    the TypeError above."""
    import ast

    from huggorm_dsl.read import DeclarationError, reading

    node = ast.parse("x = 1").body[0]
    with reading(tmp_path / "decl.py"), pytest.raises(DeclarationError) as caught:
        raise DeclarationError(node, "refused")

    assert "decl.py:1:1: refused" in str(caught.value), str(caught.value)

    # The str path is unchanged, which is what says the fix widened
    # rather than moved.
    with reading(str(tmp_path / "decl.py")), pytest.raises(DeclarationError) as same:
        raise DeclarationError(node, "refused")
    assert str(same.value) == str(caught.value)


@pytest.mark.parametrize("order", ["    @instant\n    @property", "    @property\n    @instant"])
def test_a_marker_reaches_the_function_under_a_property(tmp_path: pathlib.Path, order: str) -> None:
    """A marker records itself on the function a descriptor holds, so
    the order of `@property` and a marker decides nothing
    (nixidae/nixidae#881)."""
    from huggorm_dsl.read import read

    method = (
        read(_declaration(tmp_path, UNIMPORTABLE.replace("    @instant\n    @property", order))).classes[0].methods[0]
    )
    assert (method.prop, method.instant) == (True, True)


def test_a_marker_over_a_staticmethod_reaches_its_refusal(tmp_path: pathlib.Path) -> None:
    """A marker over a `@staticmethod` reaches the function under it,
    and the reader then refuses the static method itself."""
    from huggorm_dsl.read import DeclarationError, read

    marked = STATIC.replace("    @staticmethod", "    @instant\n    @staticmethod")
    marked = marked.replace("binding, header", "binding, header, instant")
    with pytest.raises(DeclarationError, match="@staticmethod"):
        read(_declaration(tmp_path, marked))


def test_an_accessor_declared_static_is_refused(tmp_path: pathlib.Path) -> None:
    """`@staticmethod` says the first parameter is not self, and the
    reader reads a bound method by skipping the first parameter.

    Measured with the refusal removed: `of(text)` read as `of()`. The
    parameter was gone, and every emitter would then have written a
    signature short of an argument - the shape of the `open_store(uri)`
    bug `_method`'s own docstring records.

    Reachable because the reader asks a descriptor for its function.
    A `@staticmethod` carries no `__code__` itself, and a reader that
    asked it would drop the method whole in silence
    (nixidae/nixidae#612). This is the gate (nixidae/nixidae#613)."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match="@staticmethod"):
        read(_declaration(tmp_path, STATIC))

    # A second directory, because `load` caches by path and `read`
    # would answer from the first file otherwise.
    second = tmp_path / "second"
    second.mkdir()
    classmethod_too = STATIC.replace("@staticmethod", "@classmethod")
    with pytest.raises(DeclarationError, match="@classmethod"):
        read(_declaration(second, classmethod_too))


# A bound class with one accessor behind a version branch. The corpus
# has no branch at all, so the losing arm is written here or it is
# never read (nixidae/nixidae#618).
BRANCHED_ACCESSOR = '''"""One bound class whose accessor is behind a version."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, NIX_VERSION, Cxx, Str, binding, header


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    def base16(self) -> Str:
        """The digest as lowercase hex."""
        Cxx("return self.to_string();")

    if NIX_VERSION >= (2, 0):

        def here(self) -> Str:
            """The arm this build has."""
            Cxx("return self.here();")

    else:

        def gone(self) -> Str:
            """The arm it does not."""
            Cxx("return self.gone();")
'''


def _one_file_corpus(tmp_path: pathlib.Path, source: str) -> Any:
    """A `Corpus` over one declaration.

    The real set is `huggorm_decl.corpus()`, and it is cached and
    global. A test that wants a declaration the corpus does not have
    builds its own, which the docstring on `corpus()` says is the
    supported way."""
    from huggorm_dsl.corpus import Corpus

    (tmp_path / "digest.py").write_text(source)
    return Corpus(tmp_path, nanobind=("digest.py",))


def test_a_branch_arm_that_lost_is_not_a_missing_definition(tmp_path: pathlib.Path) -> None:
    """The one definition a declaration may write that reaches nothing.

    Python resolves `NIX_VERSION` during the import, so the arm this
    build does not take is not in the module at all. The contents
    check reads the import, so it never sees that arm and needs no
    exemption for it.

    Written here because the corpus has no branch: `read.py` imports
    every declaration for exactly this reason and no declaration in
    this repo uses it, which is how the errors emitter came to see
    neither arm and say nothing (nixidae/nixidae#610)."""
    have = _one_file_corpus(tmp_path, BRANCHED_ACCESSOR)
    mod = have.module("digest.py")
    kept = {m.name for m in mod.classes[0].methods}
    assert kept == {"base16", "here"}, "the import chose an arm"


def _versioned_body(body: str) -> str:
    """A one-method declaration whose body is `body`, indented."""
    inner = "\n".join("        " + line for line in body.strip().splitlines())
    return f'''"""One bound class whose body branches on the version."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, NIX_VERSION, Cxx, Str, binding, header


@header(Local("nix/util/hash.hh"))
@binding(cxx="nix::Hash", threading="pool", blocking=False)
class Digest:
    """A digest, for a test that never compiles one."""

    def text(self) -> Str:
        """The digest as text."""
{inner}
'''


def test_a_body_with_a_version_test_is_refused(tmp_path: pathlib.Path) -> None:
    """A body is one call for every Nix (nixidae/nixidae#706). A call whose
    shape differs goes in a helper that detects the shape, so the
    reader refuses an `if` in a body instead of choosing an arm."""
    from huggorm_dsl.read import DeclarationError

    body = """
if NIX_VERSION >= (2, 0):
    Cxx("return self.now();")
else:
    Cxx("return self.past();")
"""
    with pytest.raises(DeclarationError, match="a body holds no version test"):
        _one_file_corpus(tmp_path, _versioned_body(body)).module("digest.py")


def test_the_emitter_must_write_every_method_the_reader_kept() -> None:
    """The second seam: what the reader kept, and what the emitter wrote.

    Checked against the TEXT the emitter produced, not against a
    second walk of the same `Class` objects - that would be two views
    of one decision agreeing with itself, which is the blind spot the
    reader's contents check avoids on the other side.

    `pathinfo.py` because it is the class 075 lost an accessor from,
    and `nar_size` because it is a plain one: no marker, no
    exemption, nothing else to explain its absence."""
    from huggorm_decl import corpus
    from huggorm_gen.cppgen import generate
    from huggorm_gen.cppgen.nbemit import extension

    have = corpus()
    mod = have.module("pathinfo.py")
    model = generate.declared_model()
    unit = model.module("pathinfo")
    bound = unit.bindable()
    text = extension(unit, "huggorm_bindings.pathinfo", model, chain=[], errors="", prelude=PRELUDE)
    generate.census_written(mod, bound, text)

    lost = text.replace('def("nar_size"', 'def("not_that_one"')
    assert lost != text, "the emitter no longer writes nar_size at all"
    with pytest.raises(TypeError, match="nar_size"):
        generate.census_written(mod, bound, lost)


def test_a_dropped_method_is_missed_though_another_class_binds_its_name() -> None:
    """`ErrorInfo.pos` dropped, and `Trace.pos` still bound in the same
    unit. One set of names for the unit passed it (nixidae/nixidae#875)."""
    from huggorm_decl import corpus
    from huggorm_gen.cppgen import generate
    from huggorm_gen.cppgen.nbemit import extension

    mod = corpus().module("path.py")
    model = generate.declared_model()
    unit = model.module("path")
    bound = unit.bindable()
    text = extension(unit, "huggorm_bindings.path", model, chain=[], errors="", prelude=PRELUDE)
    generate.census_written(mod, bound, text)

    at = text.index('(m, "ErrorInfo"')
    tail = text[at:]
    lost = text[:at] + tail.replace('.def("pos"', '.def("not_pos"', 1)
    assert lost != text, "ErrorInfo no longer binds pos"
    assert '.def("pos"' in lost, "Trace.pos is gone too"
    with pytest.raises(TypeError, match=r"ErrorInfo\.pos\(\)"):
        generate.census_written(mod, bound, lost)


def test_a_function_the_emitter_writes_another_way_is_not_missing() -> None:
    """Three declared functions that are not bound names, and none of
    them is exempt by name.

    `_init_libstore` is `@startup`, emitted as a CALL at module init;
    `_translate_nix_error` is a `@translator`, emitted as a
    registration; and `open_store` carries `@constructs(Store)`,
    emitted as that class's `nb::new_` - a caller
    writes `Store(uri)` and never the function. `store.py` has the
    first and the third, and `path.py` the first two.

    Without the third the census would fail the real corpus, which is
    how it was found."""
    from huggorm_decl import corpus
    from huggorm_gen.cppgen import generate
    from huggorm_gen.cppgen.nbemit import extension

    have = corpus()
    model = generate.declared_model()
    for stem, shapes in (
        ("store", {"open_store", "_init_libstore"}),
        ("path", {"_init_libstore", "_translate_nix_error"}),
    ):
        mod = have.module(f"{stem}.py")
        assert shapes <= {f.name for f in mod.functions}
        unit = model.module(stem)
        text = extension(unit, f"huggorm_bindings.{stem}", model, chain=[], errors="", prelude=PRELUDE)
        assert 'def("open_store"' not in text, "it is a constructor, not a name"
        generate.census_written(mod, unit.bindable(), text)


def test_the_codegen_runs_the_written_census(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    """The census is called for every module the codegen emits.

    Same argument as the two wiring tests above: the tests that drive
    the function say nothing about the line that reaches it."""
    from huggorm_gen.cppgen import generate

    ran = []
    monkeypatch.setattr(generate, "census_written", lambda mod, bound, text: ran.append(mod.name))
    assert generate.main(str(tmp_path)) == 0
    assert "pathinfo" in ran, ran


def test_a_catch_brings_the_header_that_declares_it() -> None:
    """The other half of the same rule, and the same measurement.

    The emitted translator catches `nix::InvalidPath`,
    `nix::BadStorePathName` and their kind. Until 2026-09-05 the three
    headers that declare them sat in `cpp/errors.hpp`, which every
    emitted file includes - a fact about generated code, written into
    a file a person maintains (nixidae/nixidae#627).

    `decl/errors.py` names the header in each `@throws`,
    and the emitter writes the include beside the chain.

    NOT load-bearing, measured before this was written: removing all
    three from the header still compiled, because `path.cpp` reaches
    `nix::InvalidPath` through `nix/store/path.hh`'s own transitive
    include. So the compiler cannot gate this either, and the emitted
    TEXT is what can.

    A file with NO translator is the control. It catches nothing, so
    it asks for none of them."""
    from huggorm_gen.cppgen.generate import declared_model
    from huggorm_gen.cppgen.nbemit import extension

    headers = declared_model().errors.headers
    assert [h.name for h in headers] == [
        "huggorm_decl/cpp/eval_errors.hpp",
        "nix/expr/attr-path.hh",
        "nix/expr/eval-error.hh",
        "nix/store/store-api.hh",
        "nix/store/store-dir-config.hh",
        "nix/util/error.hh",
        "nix/util/signals.hh",
        "nlohmann/json.hpp",
    ], headers

    unit = declared_model().module("path")
    assert unit.translators, "the control below means nothing otherwise"
    text = extension(
        unit, "huggorm_bindings.path", declared_model(), chain=[], errors="", prelude=PRELUDE, error_headers=headers
    )
    for h in headers:
        assert h.line in text, h

    without = extension(unit, "huggorm_bindings.path", declared_model(), chain=[], errors="", prelude=PRELUDE)
    assert '#include "nix/store/store-dir-config.hh"' not in without, (
        "the headers come from the derivation, not from a fixed list"
    )


@pytest.mark.parametrize(
    ("throws", "refusal"),
    [
        # A catch whose type the emitted file reaches only by accident
        # (nixidae/nixidae#627).
        ('@throws("nix::Error")', "missing 1 required positional argument: 'header'"),
        ('@throws("nix::Error", "nix/util/error.hh")', r'@throws takes Std\("x"\) or Local'),
        ('@throws(Local("nix/util/error.hh"), "nix::Error")', r"@throws names C\+\+, so it takes a string"),
    ],
)
def test_a_caught_error_names_its_type_and_its_header(tmp_path: pathlib.Path, throws: str, refusal: str) -> None:
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match=refusal):
        read(
            _declaration(
                tmp_path,
                f"from huggorm_dsl.declare import Local, throws\n\n\n{throws}\nclass NixError(Exception):\n    pass\n",
            )
        )


@pytest.mark.parametrize(
    ("source", "refusal"),
    [
        ("class Helper:\n    pass\n", "Helper: a class with no marker declares an exception"),
        ('@binding(cxx="x::Broken")\nclass Broken(Exception):\n    pass\n', "@binding is not legal on a error"),
        (
            '@throws("x::Broken", Local("x.hpp"))\n@binding(cxx="x::Stream")\nclass Stream:\n    pass\n',
            "@throws is not legal on a class",
        ),
    ],
)
def test_an_exception_and_a_bound_class_take_their_own_markers(
    tmp_path: pathlib.Path, source: str, refusal: str
) -> None:
    """A class that derives from no exception and carries no marker is
    refused. The module transform would copy it through, and no model
    entry and no catch clause would know it - a silent skip."""
    from huggorm_dsl.read import DeclarationError, read

    path = _declaration(
        tmp_path,
        "from huggorm_dsl.declare import "
        "Local, binding, throws\n\n\n"
        "class NixError(Exception):\n"
        "    pass\n\n\n" + source,
    )
    with pytest.raises(DeclarationError, match=refusal):
        read(path)


def test_a_reader_reads_a_record(tmp_path: pathlib.Path) -> None:
    """A part past the message crosses through the reader template,
    which takes a record. A scalar there would only fail to compile."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    path = _declaration(tmp_path, READERLESS.replace("    _wire", '    reader = "huggorm::error_info"\n    _wire', 1))
    with pytest.raises(TypeError, match="part 'code' is a scalar"):
        _errors(read(path), ir)


LOCAL_PART = """
from huggorm_dsl.declare import Local, I64, throws


@throws("nix::Error", Local("nix/util/error.hh"))
class NixError(Exception):
    reader = "huggorm::error_info"
    _wire_fields = (("message", str), ("colored", str))
    _local_fields = (("code", I64),)

    def __init__(self, message, colored=None, code=None):
        pass
"""


def test_a_local_part_is_read_as_a_wire_part_is(tmp_path: pathlib.Path) -> None:
    """A part that stays in process still comes off the caught
    exception through the reader, so the reader's rule holds for it."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    path = _declaration(tmp_path, LOCAL_PART)
    with pytest.raises(TypeError, match="part 'code' is a scalar"):
        _errors(read(path), ir)


def test_a_constructor_takes_the_wire_parts_before_the_local_ones(tmp_path: pathlib.Path) -> None:
    """`as_error` passes every part by position, so a constructor in
    another order would put one part in another's place."""
    from huggorm_dsl.read import DeclarationError, read

    path = _declaration(tmp_path, LOCAL_PART.replace("colored=None, code=None", "code=None, colored=None"))
    with pytest.raises(DeclarationError, match="the catch passes"):
        read(path)


def test_the_cxx_does_not_reach_the_emitted_module() -> None:
    """`@throws` and `reader` name C++, so they go nowhere a caller
    can see.

    A caller catches `huggorm_bindings.errors.InvalidPath` and can do
    nothing with the name of a nix header. Drop `module`'s strip and
    this fails."""
    import ast

    from huggorm_decl import corpus
    from huggorm_gen.cppgen import pyerrors

    have = corpus()
    tree = have.resolved(have.errors)
    text = pyerrors.module(tree, "doc", "pkg")
    lines = [ln.strip() for ln in text.splitlines()]
    assert not [ln for ln in lines if ln.startswith("@throws")], text
    assert not [ln for ln in lines if ln.startswith("reader =")], text
    # The classes still arrive, so the absence above is a strip and
    # not an empty module. Prose may still say "cxx" - a docstring
    # explaining the declaration is not a line a caller can act on -
    # so the assertions above look at ASSIGNMENTS.
    assert "class InvalidPath" in text
    ast.parse(text)


def test_emitting_the_module_leaves_the_declaration_alone() -> None:
    """The tree is SHARED, so a transform that mutates it poisons the
    next reader.

    `corpus()` is cached for the process and hands every emitter the
    same tree. `module` stripped `cxx` and `header` in place, so any
    reader after it saw an exception declaration with no C++ in it:
    `chain` would emit a translator catching NOTHING and `headers` an
    empty include block. Both compile, and both are silent - this
    repo's named failure mode.

    It went unnoticed because `generate.py` happens to call
    `error_chain` BEFORE `module`. Reversing those two lines is the
    perturbation, and it needs no test to be a bug.

    Found 2026-09-05, by `headers` reading [] where the same call had
    read three headers a moment earlier."""
    from huggorm_decl import corpus
    from huggorm_gen.cppgen import pyerrors

    have = corpus()
    tree = have.resolved(have.errors)

    before = ast.dump(tree)
    pyerrors.module(tree, "doc", "pkg")
    assert ast.dump(tree) == before, "the transform kept its hands off the tree"
    assert "nix::InvalidPath" in before


# Where each standard name a body spells is declared. The check of the
# runtime header's fixed set, not a table any emitter reads.
BODY_STD = {
    "std::invalid_argument": "stdexcept",
    "std::runtime_error": "stdexcept",
    "std::out_of_range": "stdexcept",
    "std::string": "string",
    "std::string_view": "string_view",
    "std::nullopt": "optional",
    "std::optional": "optional",
    "std::int64_t": "cstdint",
    "std::uint64_t": "cstdint",
    "std::uint32_t": "cstdint",
    "std::uint8_t": "cstdint",
    "std::size_t": "cstddef",
    "std::filesystem": "filesystem",
    "std::vector": "vector",
    "std::set": "set",
    "std::map": "map",
    "std::variant": "variant",
    "std::get_if": "variant",
    "std::holds_alternative": "variant",
    "std::move": "utility",
    "std::to_underlying": "utility",
    "std::pair": "utility",
    "std::less": "functional",
    "std::function": "functional",
    "std::numeric_limits": "limits",
    "std::sort": "algorithm",
    "std::ranges": "algorithm",
    "std::memory_order_relaxed": "atomic",
    "std::memory_order_acquire": "atomic",
    "std::atomic": "atomic",
    "std::make_shared": "memory",
    "std::shared_ptr": "memory",
    "std::dynamic_pointer_cast": "memory",
    "std::tie": "tuple",
    "std::ostringstream": "sstream",
}


def test_the_runtime_header_declares_what_the_bodies_spell() -> None:
    """A hand-written body is text no type speaks for, so every unit
    includes one fixed set through the runtime header.

    The compiler cannot gate this. Measured for nixidae/nixidae#627:
    with `<stdexcept>` removed from every file, the build still
    compiles, because Nix's own headers reach it. So this reads the
    TEXT. A name `BODY_STD` does not know fails here, and that is the
    point: its header is added on purpose, never found by accident."""
    from huggorm_gen.cppgen import nbemit
    from huggorm_gen.cppgen.generate import declared_model

    model = declared_model()
    bodies = [b.text for cls in model.classes.values() for m in cls.callables if (b := m.cxx_body) is not None]
    bodies += [b.text for fn in model.functions.values() if (b := fn.cxx_body) is not None]
    spelled = set(re.findall(r"std::\w+", "\n".join(bodies)))
    assert "std::invalid_argument" in spelled, "the control"
    unknown = spelled - BODY_STD.keys()
    assert not unknown, f"no header known for {sorted(unknown)}"
    runtime = (pathlib.Path(nbemit.__file__).parent / nbemit.RUNTIME_HEADER).read_text()
    missing = {BODY_STD[n] for n in spelled} - set(re.findall(r"#include <(\w+)>", runtime))
    assert not missing, f"the runtime header lacks {sorted(missing)}"


NESTED = '''"""An alias two containers down."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header


@header(Local("nix/store/derivations.hh"))
@binding(cxx="nix::Thing", threading="pool", blocking=False)
class Thing:
    """Holds a map of lists."""

    def groups(self) -> Opt[Map[Str, Vec[Str]]]:
        """Each name, and what it holds."""
        Cxx("return self.groups;")
'''


def test_an_alias_is_resolved_at_any_depth(tmp_path: pathlib.Path) -> None:
    """The structure comes from the imported annotation, not its text.

    The reader used to peel ONE container off a spelling with
    `removeprefix`, so `dict[str, list[Str]]` reached the emitter with
    a bare `Str` it could not resolve."""
    from huggorm_dsl.read import Origin, read

    t = read(_declaration(tmp_path, NESTED)).classes[0].methods[0].ret
    assert t is not None
    assert (t.origin, t.required.origin, t.required.element.origin) == (Origin.OPTIONAL, Origin.DICT, Origin.LIST)
    leaf = t.leaf
    assert leaf.python == "str"
    assert leaf.cxx is not None and leaf.cxx.spelling == "std::string"
    assert t.python == "dict[str, list[str]] | None"


QUOTED = '''"""A quoted annotation."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header


@header(Local("nix/store/derivations.hh"))
@binding(cxx="nix::Thing", threading="pool", blocking=False)
class Thing:
    """Says its type as text."""

    def name(self) -> "Str":
        """Its name."""
        Cxx("return self.name;")
'''

UNIMPORTED = QUOTED.replace('-> "Str"', "-> Elsewhere")


@pytest.mark.parametrize(
    ("source", "said"),
    [
        (QUOTED, "unquoted"),
        (UNIMPORTED, "Elsewhere"),
    ],
)
def test_an_annotation_the_import_cannot_resolve_is_refused(tmp_path: pathlib.Path, source: str, said: str) -> None:
    """A quote is text, and a name the file never imported arrives as
    a `ForwardRef`. The reader takes neither as a type."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match=said):
        read(_declaration(tmp_path, source))


# A tree whose walk names what the class binds, or not. `{kinds}` is
# filled per case.
WALKED = '''"""One proxy that holds others."""

from huggorm_dsl.declare import (
    Local, Map, Opt, Vec, I64, Cxx, Items, Leaf, Str, binding, header, tree)


@header(Local("nix/expr/value.hh"))
@tree(kind="type_name", kinds={kinds})
@binding(cxx="nix::Value", threading="pool", blocking=True)
class Node:
    """A node of a tree."""

    def type_name(self) -> Str:
        """What this node is."""
        Cxx("return self.type_name();")

    def size(self) -> I64:
        """How many it holds."""
        Cxx("return self.size();")
'''


@pytest.mark.parametrize(
    ("kinds", "refusal"),
    [
        ('{"list": Items(size="size", item="at")}', "names ['at']"),
        ('{"bytes": Leaf("bytes", "size")}', "a tree leaf is a bytes"),
    ],
)
def test_a_tree_that_names_what_the_class_lacks_is_refused(tmp_path: pathlib.Path, kinds: str, refusal: str) -> None:
    """The server walks a tree by the names `@tree` gives. A name the
    class does not bind would fail on the first walk, as an
    AttributeError a remote caller sees as an internal error; a leaf
    type with no arm would fail the same way in the codec. The build
    refuses both."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    module = read(_declaration(tmp_path, WALKED.replace("{kinds}", kinds)))
    with pytest.raises(TypeError, match=re.escape(refusal)):
        ir.ClassModel.of(module.classes[0], "pkg", "mod", ir.Resolver.of(module))


STREAMED = '''"""A class whose override takes or answers bytes."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Bytes, binding, header, in_process, virtual


@in_process
@header(Local("x.hpp"))
@binding(cxx="x::Stream")
class Stream:
    """A stream."""

    @virtual
    def DECLARED:
        """."""
'''


def _stream(tmp_path: pathlib.Path, declared: str) -> Any:
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    unit = ir.ModuleModel.of(read(_declaration(tmp_path, STREAMED.replace("DECLARED", declared))), "")
    return unit.classes[0]


def test_a_virtual_crosses_bytes_as_a_string(tmp_path: pathlib.Path) -> None:
    """The C++ side of a trampoline runs without the GIL, so its bytes
    are a `std::string`, converted where the GIL is held."""
    from huggorm_gen.cppgen import nbemit

    text = "\n".join(nbemit.trampoline(_stream(tmp_path, "swap(self, data: Bytes) -> Bytes")))
    assert "std::string swap(const std::string & data) override" in text
    assert ".attr(nb_ticket.key)(to_bytes(data))" in text
    assert "return from_bytes(nb::cast<nb::bytes>(answer));" in text


def test_a_virtual_answers_a_list_of_bytes_as_strings(tmp_path: pathlib.Path) -> None:
    """Each item converts as a single `Bytes` answer does."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    text = "\n".join(nbemit.trampoline(_stream(tmp_path, "give(self) -> Vec[Bytes]")))
    assert "std::vector<std::string> give() override" in text
    assert "return from_bytes(nb::cast<std::vector<nb::bytes>>(answer));" in text
    unit = ir.ModuleModel.of(read(_declaration(tmp_path, STREAMED.replace("DECLARED", "give(self) -> Vec[Bytes]"))), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    bound = nbemit.Emitter(model, unit).bind_function(unit.classes[0])
    assert "std::vector<std::string> answer;" in bound, bound


def test_a_virtual_refuses_a_list_of_bytes_parameter(tmp_path: pathlib.Path) -> None:
    from huggorm_gen.cppgen import nbemit

    with pytest.raises(TypeError, match="Stream"):
        nbemit.trampoline(_stream(tmp_path, "take(self, data: Vec[Bytes]) -> None"))


POSTED = '''"""A stream whose write Nix need not wait for."""

from huggorm_dsl.declare import (
    Local,
    Map,
    Opt,
    Vec,
    Bytes, binding, calls_back, header, in_process, posted, virtual)


@in_process
CALLS_BACK
@header(Local("x.hpp"))
@binding(cxx="x::Stream")
class Stream:
    """A stream."""

    @virtual
    @posted
    def DECLARED:
        """."""
'''


@pytest.mark.parametrize(
    ("calls_back", "declared", "refusal"),
    [
        ("", "write(self, data: Bytes) -> None", "needs a @calls_back class"),
        ("@calls_back", "swap(self, data: Bytes) -> Bytes", "needs a hook that answers nothing"),
    ],
)
def test_posted_refuses_a_hook_no_caller_could_leave(
    tmp_path: pathlib.Path, calls_back: str, declared: str, refusal: str
) -> None:
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    module = read(_declaration(tmp_path, POSTED.replace("CALLS_BACK", calls_back).replace("DECLARED", declared)))
    with pytest.raises(TypeError, match=refusal):
        ir.ClassModel.of(module.classes[0], "pkg", "mod", ir.Resolver.of(module))


def test_posted_reaches_the_hook_table(tmp_path: pathlib.Path) -> None:
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    module = read(
        _declaration(
            tmp_path,
            POSTED.replace("CALLS_BACK", "@calls_back").replace("DECLARED", "write(self, data: Bytes) -> None"),
        )
    )
    cls = ir.ClassModel.of(module.classes[0], "pkg", "mod", ir.Resolver.of(module))
    assert [(m.name, m.posted) for m in cls.hooks] == [("write", True)]


BATCHED = '''"""A tree whose reads come one at a time or many at once."""

from huggorm_dsl.declare import (
    Local,
    Map,
    Opt,
    Vec,
    Str,
    Bytes, batch_of, binding, calls_back, header, in_process, virtual)


@in_process
CALLS_BACK
@header(Local("x.hpp"))
@binding(cxx="x::Tree")
class Tree:
    """A tree."""

    @virtual
    def read_file(self, path: Str) -> Bytes:
        """."""

    @virtual
    @batch_of("ITEM")
    def DECLARED:
        """."""
'''


def _batched(tmp_path: pathlib.Path, calls_back: str, item: str, declared: str) -> Any:
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    text = BATCHED.replace("CALLS_BACK", calls_back).replace("ITEM", item).replace("DECLARED", declared)
    module = read(_declaration(tmp_path, text))
    return ir.ClassModel.of(module.classes[0], "pkg", "mod", ir.Resolver.of(module))


@pytest.mark.parametrize(
    ("calls_back", "item", "declared", "refusal"),
    [
        ("", "read_file", "read_files(self, paths: Vec[Str]) -> Vec[Bytes]", "needs a @calls_back class"),
        ("@calls_back", "read_link", "read_files(self, paths: Vec[Str]) -> Vec[Bytes]", "no @virtual of that name"),
        ("@calls_back", "read_file", "read_files(self, paths: Vec[Str]) -> Bytes", "answers a list of `bytes`"),
        ("@calls_back", "read_file", "read_files(self, path: Str) -> Vec[Bytes]", "takes a list of `str`"),
    ],
)
def test_batch_of_refuses_what_its_item_cannot_answer(
    tmp_path: pathlib.Path, calls_back: str, item: str, declared: str, refusal: str
) -> None:
    """The runtime answers a missing batch by calling its item once
    for each argument, so the batch must be the item's shape, listed."""
    with pytest.raises(TypeError, match=re.escape(refusal)):
        _batched(tmp_path, calls_back, item, declared)


def test_batch_of_reaches_the_hook_table_and_leaves_the_protocol(tmp_path: pathlib.Path) -> None:
    """A program's async object need not write the batch: the Protocol
    leaves it out, and the hook table names its item."""
    from huggorm_gen import ir
    from huggorm_gen.pygen import emitter

    cls = _batched(tmp_path, "@calls_back", "read_file", "read_files(self, paths: Vec[Str]) -> Vec[Bytes]")
    assert [(m.name, m.batch_of) for m in cls.hooks] == [("read_file", ""), ("read_files", "read_file")]
    model = ir.Model({cls.name: cls}, {}, {}, {}, ir.Errors("", {}), ())
    protocols = ast.unparse(emitter.protocol_module(model))
    assert "async def read_file(" in protocols
    assert "read_files" not in protocols


SPELLED = '''"""A class whose markers are spelled CLASS_MARKER and METHOD_MARKER."""

import typing

import huggorm_dsl.declare as d
from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header, throws
from huggorm_dsl.declare import instant as fast


CLASS_MARKER
@header(Local("x.hpp"))
class Stream:
    """A stream."""

    METHOD_MARKER
    def name(self) -> Str:
        """."""
        Cxx("return self.name;")
'''


@pytest.mark.parametrize(
    ("class_marker", "method_marker"),
    [
        ('@binding(cxx="x::Stream", blocking=False)', "@fast"),
        ('@d.binding(cxx="x::Stream", blocking=False)', "@d.instant"),
    ],
)
def test_a_marker_is_read_from_the_import_whatever_its_spelling(
    tmp_path: pathlib.Path, class_marker: str, method_marker: str
) -> None:
    """A marker records itself on what it marks, so an alias and the
    attribute form say what the bare name says (nixidae/nixidae#881)."""
    from huggorm_dsl.read import read

    module = read(
        _declaration(tmp_path, SPELLED.replace("CLASS_MARKER", class_marker).replace("METHOD_MARKER", method_marker))
    )
    (cls,) = module.classes
    assert (cls.decl.cxx, cls.decl.blocking) == ("x::Stream", False)
    assert [(m.name, m.instant) for m in cls.methods] == [("name", True)]


@pytest.mark.parametrize(
    ("class_marker", "method_marker", "refusal"),
    [
        ('@typing.final\n@binding(cxx="x::Stream")', "", "not a marker"),
        ('@binding(cxx="x::Stream")', "@typing.final", "not a marker"),
        ('@binding(cxx="x::Stream")\n@fast', "", "not legal on a class"),
        ('@binding(cxx="x::Stream")', "@d.binds", "needs arguments"),
        ('@binding(cxx="x::Stream")', '@d.cxx_name("a")\n    @d.cxx_name("b")', "may appear once"),
        ('@binding(cxx="x::Stream")', "@d.blocks\n    @fast", "cannot both be set"),
        ('@binding(cxx="x::Stream")', "@fast\n    @d.blocks", "@blocks and @instant cannot both be set"),
        (
            '@binding(cxx="x::Stream")\n@d.wire_value()\n@d.in_process',
            "",
            "@in_process and @wire_value cannot both be set",
        ),
        ('@binding(cxx="x::Stream")\n@d.calls_back', "", "@calls_back needs @in_process"),
        ('@binding(cxx="x::Stream")', "@d.posted", "@posted needs @virtual"),
    ],
)
def test_a_marker_is_checked_by_what_it_recorded(
    tmp_path: pathlib.Path, class_marker: str, method_marker: str, refusal: str
) -> None:
    """A decorator that records no mark reaches no output, so it is
    refused rather than dropped."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match=refusal):
        read(
            _declaration(
                tmp_path, SPELLED.replace("CLASS_MARKER", class_marker).replace("METHOD_MARKER", method_marker)
            )
        )


@pytest.mark.parametrize(
    ("stray", "refusal"),
    [
        (
            '@typing.final\n@throws("x::Broken", Local("x.hpp"))\nclass Broken(Exception):\n    """."""\n',
            "Broken: a decorator here is not a marker",
        ),
        ('@typing.final\ndef stray() -> Str:\n    """."""\n', r"stray \(function\) reaches no output"),
    ],
)
def test_a_foreign_decorator_alone_is_refused(tmp_path: pathlib.Path, stray: str, refusal: str) -> None:
    """The marks decide whether a definition is bound, not the
    decorators. A decorator that records no mark is still refused, on
    an exception and on a free function (nixidae/nixidae#900)."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match=refusal):
        read(
            _declaration(
                tmp_path,
                SPELLED.replace("CLASS_MARKER", '@binding(cxx="x::Stream")').replace("METHOD_MARKER", "")
                + "\n\n"
                + stray,
            )
        )


def test_a_read_decl_is_frozen_and_keeps_its_base(tmp_path: pathlib.Path) -> None:
    """The reader builds each `Decl` whole, so a later reader cannot
    change one (nixidae/nixidae#901). The base is the field it set last."""
    import dataclasses

    from huggorm_dsl.read import read

    module = read(
        _declaration(
            tmp_path,
            SPELLED.replace("CLASS_MARKER", '@binding(cxx="x::Stream")\n@d.in_process').replace("METHOD_MARKER", "")
            + '''

@binding(cxx="x::Sub")
@d.in_process
@header(Local("x.hpp"))
class Sub(Stream):
    """A sub-stream."""
''',
        )
    )
    sub = next(c for c in module.classes if c.name == "Sub")
    assert sub.decl.base == "Stream"
    with pytest.raises(dataclasses.FrozenInstanceError):
        sub.decl.base = ""  # type: ignore[misc]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('@header(Local("x.hpp"))', '@header("x.hpp")'),
        ("METHOD_MARKER", '@d.needs("m.hpp")'),
        ("METHOD_MARKER", '@d.needs(Local("m.hpp"), "n.hpp")'),
    ],
)
def test_a_header_is_an_include_not_a_string(tmp_path: pathlib.Path, old: str, new: str) -> None:
    """A bare string says neither `<x>` nor `"x"`, so `@header` and
    `@needs` refuse one (nixidae/nixidae#938)."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match=r'takes Std\("x"\) or Local'):
        read(
            _declaration(
                tmp_path,
                SPELLED.replace(old, new)
                .replace("CLASS_MARKER", '@binding(cxx="x::Stream")')
                .replace("METHOD_MARKER", ""),
            )
        )


def test_stacked_needs_keep_every_header(tmp_path: pathlib.Path) -> None:
    """`@needs` is repeatable, so a second one adds headers. It does not
    replace the first."""
    from huggorm_dsl.declare import Local
    from huggorm_dsl.read import read

    module = read(
        _declaration(
            tmp_path,
            SPELLED.replace(
                "CLASS_MARKER", '@d.needs(Local("c1.hpp"))\n@d.needs(Local("c2.hpp"))\n@binding(cxx="x::Stream")'
            ).replace("METHOD_MARKER", '@d.needs(Local("m1.hpp"))\n    @d.needs(Local("m2.hpp"))'),
        )
    )
    (cls,) = module.classes
    assert cls.decl.headers == (Local("c1.hpp"), Local("c2.hpp"))
    assert [m.headers for m in cls.methods] == [(Local("m1.hpp"), Local("m2.hpp"))]


OPTIONAL_LIST = '''"""A return the emitter cannot convert."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Str, binding, header


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

    def paths(self) -> RETURNS:
        """Some paths."""
'''


@pytest.mark.parametrize("returns", ["Opt[Vec[Str]]", "Opt[Map[Str, Str]]"])
def test_an_optional_container_return_is_refused(tmp_path: pathlib.Path, returns: str) -> None:
    """Nothing converts the payload of an optional, so nanobind would
    hand Python a set where the declaration says list (nixidae/nixidae#711)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    unit = ir.ModuleModel.of(read(_declaration(tmp_path, OPTIONAL_LIST.replace("RETURNS", returns))), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    with pytest.raises(TypeError, match="has no conversion"):
        nbemit.Emitter(model, unit).bind_function(unit.classes[0])


KEYED = '''"""A store that answers a map keyed by a value."""

from huggorm_dsl.declare import Local, Map, Opt, Cxx, Str, binding, header, wire_value


@header(Local("nix/store/path.hh"))
@binding(cxx="nix::StorePath", threading="pool", blocking=False)
@wire_value(SEMANTICS)
class Key:
    """A value."""

    def __init__(self, name: Str) -> None:
        """."""
        Cxx("new (self) nix::StorePath{name};")

    def name(self) -> Str:
        """."""
        Cxx("return std::string{self.name()};")


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

    def paths(self) -> Map[KEY, Opt[Str]]:
        """Some paths."""
        Cxx("return {};")
'''

ORDERED = 'compare="cxx", order=True'


def _keyed(tmp_path: pathlib.Path, semantics: str, key: str) -> Any:
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    return ir.ModuleModel.of(
        read(_declaration(tmp_path, KEYED.replace("SEMANTICS", semantics).replace("KEY", key))), ""
    )


def test_a_map_keyed_by_an_ordered_value_names_its_key(tmp_path: pathlib.Path) -> None:
    """The key's own C++, its Python class and its wire, all from the
    one declaration (nixidae/nixidae#1709)."""
    from huggorm_gen.payload._callspec import Wire, WireKind
    from huggorm_gen.pygen import emitter

    unit = _keyed(tmp_path, ORDERED, "Key")
    returns = next(c for c in unit.classes if c.name == "Store").methods[0].returns
    assert returns.cxx == "std::map<nix::StorePath, std::optional<std::string>>"
    assert returns.spelling == "dict[Key, str | None]"
    wire = emitter._wire(returns)
    assert wire is not None and wire.key == Wire(WireKind.VALUE, "Key")


@pytest.mark.parametrize(
    ("semantics", "key"),
    [("", "Key"), ('compare="cxx"', "Key"), ("order=True", "Key"), (ORDERED, "Store")],
)
def test_a_map_key_with_no_cxx_order_is_refused(tmp_path: pathlib.Path, semantics: str, key: str) -> None:
    """`std::map` orders the key with the C++ `<`, and a Python dict
    hashes it by `==`. Both must be the C++ type's own."""
    with pytest.raises(TypeError, match="a map is keyed by str or by a wire value"):
        _keyed(tmp_path, semantics, key)


def test_a_map_keyed_by_a_container_is_refused(tmp_path: pathlib.Path) -> None:
    from huggorm_dsl.read import DeclarationError

    with pytest.raises(DeclarationError, match="a map is keyed by Str or by a declared class"):
        _keyed(tmp_path, ORDERED, "Opt[Str]")


ABSENT_CONTAINER = '''"""A container parameter that may be omitted."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, Str, binding, header


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

    def add(self, names: Opt[PARAM] = None) -> None:
        """Add some names."""
        Cxx("self.add(names);")
'''


@pytest.mark.parametrize(
    ("param", "held"),
    [("Vec[Str]", "std::vector<std::string>"), ("Map[Str, Str]", "std::map<std::string, std::string>")],
)
def test_an_absent_container_parameter_is_an_empty_one(tmp_path: pathlib.Path, param: str, held: str) -> None:
    """nanobind's container casters refuse None, so the binding takes
    an optional and opens it to an empty container (nixidae/nixidae#641,
    nixidae/nixidae#711)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    unit = ir.ModuleModel.of(read(_declaration(tmp_path, ABSENT_CONTAINER.replace("PARAM", param))), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    names = unit.classes[0].methods[0].params[0]
    assert names.absent
    assert names.type.container and not names.type.optional
    emit = nbemit.Emitter(model, unit)
    emitted = emit.bind_function(unit.classes[0])
    assert f"const std::optional<{held}> & names_" in emitted and f"names_.value_or({held}{{}})" in emitted, emitted
    # The only optional in the unit, and nanobind casts it only with
    # this header: without it the cast fails at run time.
    assert "#include <nanobind/stl/optional.h>" in emit.includes(unit.classes, ())


SET_PARAM = '''"""A derived method whose parameter libstore holds as a set."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Str, binding, header


@header(Local("nix/store/path.hh"))
@binding(cxx="nix::StorePath", collection="nix::StorePathSet",
         threading="pool", blocking=False)
class StorePath:
    """A store path."""


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

    def names(self, paths: PARAM) -> Vec[Str]:
        """Their names."""
'''


def _set_param(tmp_path: pathlib.Path, param: str) -> str:
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    unit = ir.ModuleModel.of(read(_declaration(tmp_path, SET_PARAM.replace("PARAM", param))), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    store = next(c for c in unit.classes if c.name == "Store")
    return nbemit.Emitter(model, unit).bind_function(store)


def test_a_collection_parameter_alone_gets_a_body(tmp_path: pathlib.Path) -> None:
    """A `list[StorePath]` with nothing else to convert was bound by
    pointer, so the C++ got a vector where it takes a StorePathSet
    (nixidae/nixidae#874)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    source = SET_PARAM.replace(
        "def names(self, paths: PARAM) -> Vec[Str]:", "def forget(self, paths: Vec[StorePath]) -> None:"
    )
    assert "def forget" in source
    unit = ir.ModuleModel.of(read(_declaration(tmp_path, source)), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    store = next(c for c in unit.classes if c.name == "Store")
    emitted = nbemit.Emitter(model, unit).bind_function(store)
    assert "forget(as_set<nix::StorePathSet>(paths))" in emitted, emitted


def test_a_free_function_bound_by_name_refuses_a_conversion(tmp_path: pathlib.Path) -> None:
    """Bound by name, nothing converts an argument (nixidae/nixidae#874)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    source = (
        SET_PARAM.replace(
            "from huggorm_dsl.declare import Local, Map, Opt, Vec, Str, binding, header",
            "from huggorm_dsl.declare import Local, Map, Opt, Vec, Str, binding, binds, header",
        ).replace("PARAM", "Vec[StorePath]")
        + '''

@binds("nix::forget")
def forget(paths: Vec[StorePath]) -> None:
    """Forget them."""
'''
    )
    unit = ir.ModuleModel.of(read(_declaration(tmp_path, source)), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    fn = next(f for f in unit.functions if f.name == "forget")
    with pytest.raises(TypeError, match=r"\['paths'\]"):
        nbemit.Emitter(model, unit).free_function(fn)


def test_a_free_function_keeps_its_docstring(tmp_path: pathlib.Path) -> None:
    """As a method does: `help(huggorm.compress)` reads the compiled function (nixidae/nixidae#2070)."""
    emitted = _bytes(
        tmp_path,
        '''
@binds("nix::settle")
def settle(count: U64) -> None:
    """Settle *count* of them.

    Says "done"."""


@needs(Local("nix/util/types.hh"))
def carried(data: Bytes) -> Bytes:
    """Carry it."""
    Cxx("return data;")


@needs(Local("nix/util/types.hh"))
def silent(data: Bytes) -> Bytes:
    Cxx("return data;")
''',
    )
    assert r'm.def("settle", &nix::settle, "count"_a, "Settle *count* of them. Says \"done\".");' in emitted, emitted
    assert '}, "data"_a, "Carry it.");' in emitted, emitted
    assert '}, "data"_a);' in emitted, emitted


def test_an_absent_list_over_a_set_converts_what_it_opens(tmp_path: pathlib.Path) -> None:
    """The binding opens the optional to a vector, and `as_set` takes
    that vector (nixidae/nixidae#711)."""
    emitted = _set_param(tmp_path, "Opt[Vec[StorePath]] = None")
    assert "as_set<nix::StorePathSet>(paths)" in emitted, emitted


def test_an_optional_list_over_a_set_is_refused(tmp_path: pathlib.Path) -> None:
    """`as_set` converts a vector, not an optional one (nixidae/nixidae#711)."""
    with pytest.raises(TypeError, match=r"'paths' is a .* has no conversion"):
        _set_param(tmp_path, "Opt[Vec[StorePath]]")


# A vocabulary declared beside its user: a test declaration cannot
# import `words.py`, because the reader matches a class by the module
# the import runs, and that is the installed one.
WORDS_STORE = '''"""A store that takes and answers a vocabulary."""

from enum import StrEnum

from huggorm_dsl.declare import Local, Map, Opt, Str, Vec, Enumerated, binding, binds, header, words


@header(Local("nix/util/hash.hh"))
@words(parsed_by="nix::parseHashAlgo",
       enumerated=Enumerated("nix::HashAlgorithm"))
class HashAlgorithm(StrEnum):
    """A digest."""

    MD5 = "md5"
    SHA256 = "sha256"


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

DECLARED
'''

SCALAR_WORDS = '''
    def one(self, algo: HashAlgorithm) -> None:
        """One."""

    def maybe(self, algo: Opt[HashAlgorithm]) -> None:
        """Maybe one."""

    def answer(self) -> HashAlgorithm:
        """An answer."""

    def maybe_answer(self) -> Opt[HashAlgorithm]:
        """Maybe an answer."""
'''


def _vocabulary(tmp_path: pathlib.Path, declared: str) -> str:
    from huggorm_dsl.corpus import Corpus
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    (tmp_path / "probe.py").write_text(WORDS_STORE.replace("DECLARED", declared))
    unit = ir.ModuleModel.of(Corpus(tmp_path, nanobind=("probe.py",)).module("probe"), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    store = next(c for c in unit.classes if c.name == "Store")
    return nbemit.Emitter(model, unit).bind_function(store)


MARKED = '''
    @needs(Local("probe/{where}.hh"))
    @spells("HashAlgorithm")
    def {name}(self) -> None:
        """Marked."""
        Cxx("(void) self;")
'''


@pytest.mark.parametrize("name", ["__init__", "touch"])
def test_a_constructor_emits_what_it_needs_and_spells(tmp_path: pathlib.Path, name: str) -> None:
    """`@needs` and `@spells` on `__init__` reached no header and no
    conversion, while the same marks on a method reached both
    (nixidae/nixidae#873)."""
    from huggorm_dsl.corpus import Corpus
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    (tmp_path / "probe.py").write_text(
        WORDS_STORE.replace(
            "from huggorm_dsl.declare import Local, Map, Opt, Str, Vec, Enumerated, binding, binds, header, words",
            "from huggorm_dsl.declare import (\n"
            "    Local, Map, Opt, Str, Vec, Cxx, Enumerated, binding, binds, header,\n"
            "    needs,\n"
            "    spells, words)",
        ).replace("DECLARED", MARKED.format(where=name, name=name))
    )
    mod = Corpus(tmp_path, nanobind=("probe.py",)).module("probe")
    unit = ir.ModuleModel.of(mod, "")
    enums = {c.name: ir.EnumModel.of(c, "", "probe") for c in mod.classes if c.is_words}
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, enums, ir.Errors("", {}), (unit,))
    store = next(c for c in unit.classes if c.name == "Store")
    emitter = nbemit.Emitter(model, unit)
    assert f'#include "probe/{name}.hh"' in emitter.includes([store], [])
    assert [e.name for e in emitter._vocabularies_used([store], [])] == ["HashAlgorithm"]


def test_a_vocabulary_converts_with_no_body(tmp_path: pathlib.Path) -> None:
    """Bound by pointer, each of these took or answered the C++ enum,
    which no Python value converts to: a call that raises
    (nixidae/nixidae#711)."""
    emitted = _vocabulary(tmp_path, SCALAR_WORDS)
    for line in (
        "const auto algo = nix::parseHashAlgo(algo_);",
        "algo = nix::parseHashAlgo(*algo_);",
        "return huggorm::as_word(self.answer());",
        "return huggorm::as_word(*answer);",
    ):
        assert line in emitted, emitted
    assert "&nix::Store::" not in emitted, emitted


def test_a_vocabulary_crosses_with_the_string_caster(tmp_path: pathlib.Path) -> None:
    """A member is the string a parser takes, so its caster is the
    string one, huggorm's own (`STRINGS`), decided by the class and not
    by its spelling."""
    from huggorm_dsl.corpus import Corpus
    from huggorm_gen import ir

    (tmp_path / "probe.py").write_text(WORDS_STORE.replace("DECLARED", SCALAR_WORDS))
    unit = ir.ModuleModel.of(Corpus(tmp_path, nanobind=("probe.py",)).module("probe"), "")
    store = next(c for c in unit.classes if c.name == "Store")
    answer = next(m for m in store.bound if m.name == "answer").returns
    assert answer is not None
    assert (answer.cxx, answer.caster) == ("std::string", STRINGS)


@pytest.mark.parametrize(
    ("declared", "what"),
    [
        (
            '    def many(self, algos: Vec[HashAlgorithm]) -> None:\n        """Many."""\n',
            "Store.many: parameter 'algos'",
        ),
        ('    def answers(self) -> Map[Str, HashAlgorithm]:\n        """Answers."""\n', "Store.answers: return"),
        (
            '\n\n@binds("nix::pick")\ndef pick(algo: HashAlgorithm) -> None:\n    """Pick."""\n',
            "pick: parameter 'algo'",
        ),
    ],
)
def test_a_vocabulary_nothing_converts_is_refused(tmp_path: pathlib.Path, declared: str, what: str) -> None:
    """A container of them has no conversion line, and a free function
    with no body is bound by name (nixidae/nixidae#711)."""
    with pytest.raises(TypeError, match=f"{re.escape(what)} .* nothing converts here"):
        _vocabulary(tmp_path, declared)


NUMBERS = '''"""A vocabulary of numbers."""

from enum import IntEnum

from huggorm_dsl.declare import Enumerated, Local, header, words


@header(Local("nix/util/error.hh"))
@words(enumerated=Enumerated("nix::Verbosity",
                             spelled={{"ERROR": "lvlError", "WARN": "lvlWarn"}}))
class Verbosity(IntEnum):
    """How much Nix says."""

    ERROR = 0
    """Errors only."""

    {extra}
'''


def _numbers(tmp_path: pathlib.Path, extra: str) -> object:
    from huggorm_dsl.read import read

    (cls,) = read(_declaration(tmp_path, NUMBERS.format(extra=extra))).classes
    return cls


def test_an_intenum_vocabulary_reads_its_numbers(tmp_path: pathlib.Path) -> None:
    """The import decides which members exist, so a member behind a
    false `if` is absent, and the tree gives each one's docstring."""
    from huggorm_gen import ir

    cls = _numbers(tmp_path, 'WARN = 1\n    if False:\n        NOTICE = 2\n        """Not on this Nix."""')
    enum = ir.EnumModel.of(cls, "", "probe")  # type: ignore[arg-type]
    assert (enum.numeric, enum.base) == (True, "IntEnum")
    assert [(m.name, m.value, m.doc) for m in enum.members] == [("ERROR", 0, "Errors only."), ("WARN", 1, "")]


@pytest.mark.parametrize(
    ("extra", "match"),
    [
        ("WARN = 0", "share a value"),
        # IntEnum takes 1.0 as 1, so only the tree sees it.
        ("WARN = 1.0", "written as an int"),
    ],
)
def test_an_intenum_vocabulary_refuses(tmp_path: pathlib.Path, extra: str, match: str) -> None:
    """An alias would put one value in the switch twice, and a float
    member is not Nix's number."""
    from huggorm_dsl.read import DeclarationError

    with pytest.raises(DeclarationError, match=match):
        _numbers(tmp_path, extra)


def test_an_intenum_vocabulary_is_checked_against_its_enum(tmp_path: pathlib.Path) -> None:
    """A `static_assert` per member, with a cast because an `enum
    class` does not compare with an int, and a switch with no
    `default` (nixidae/nixidae#1052)."""
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    cls = _numbers(tmp_path, "WARN = 1")
    emitted = "\n".join(nbemit.words_conversion(ir.EnumModel.of(cls, "", "probe")))  # type: ignore[arg-type]
    assert "static_assert(static_cast<std::int64_t>(nix::Verbosity::lvlWarn) == 1," in emitted, emitted
    assert "case nix::Verbosity::lvlWarn: return 1;" in emitted, emitted
    assert "default" not in emitted, emitted


def test_an_intenum_vocabulary_in_a_signature_is_refused(tmp_path: pathlib.Path) -> None:
    """Nothing converts one at a crossing, and the vocabulary route
    would hand it over as a string."""
    from huggorm_dsl.corpus import Corpus
    from huggorm_gen import ir

    source = (
        NUMBERS.format(extra="WARN = 1").replace(
            "import Enumerated, Local, header, words", "import Enumerated, Local, binding, header, words"
        )
        + '''

@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

    def level(self) -> Verbosity:
        """A level."""
'''
    )
    (tmp_path / "probe.py").write_text(source)
    with pytest.raises(TypeError, match="IntEnum vocabulary, and it does not cross"):
        ir.ModuleModel.of(Corpus(tmp_path, nanobind=("probe.py",)).module("probe"), "")


HANDLES = '''"""A store that takes and answers handles."""

from huggorm_dsl.declare import Local, Map, Opt, Str, Vec, binding, header


@header(Local("nix/expr/value.hh"))
@binding(cxx="huggorm::Value", via="get()", threading="pool",
         blocking=False)
class Value:
    """A handle."""


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

    def METHOD
'''


@pytest.mark.parametrize(
    ("method", "what"),
    [
        ('take(self, values: Vec[Value]) -> None:\n        """Take."""', "Store.take: parameter 'values'"),
        ('give(self) -> Map[Str, Value]:\n        """Give."""', "Store.give: return"),
    ],
)
def test_a_container_of_handles_is_refused(tmp_path: pathlib.Path, method: str, what: str) -> None:
    """`via` unwraps one handle and the return wraps one. A container
    of them has neither (nixidae/nixidae#711)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    with pytest.raises(TypeError, match=f"{re.escape(what)} .* `Value` that nothing converts here"):
        ir.ModuleModel.of(read(_declaration(tmp_path, HANDLES.replace("METHOD", method))), "")


def test_a_container_of_errors_names_the_errors_module() -> None:
    """A body answering errors looks each class up by module, so a
    list of them needs the module as much as one does (nixidae/nixidae#711)."""
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    gone = ir.TypeRef.named("Gone", ir.Kind.ERROR)
    fn = ir.FunctionModel("errors", "m.m", None, (), ir.TypeRef.list_of(gone), "")
    model = ir.Model({}, {}, {}, {}, ir.Errors("", {}))
    emitter = nbemit.Emitter(model, ir.ModuleModel("m", "", (), (), (), frozenset()))
    assert emitter._errors_used((), (fn,))


BYTES_STORE = '''"""A store that takes and answers bytes."""

from huggorm_dsl.declare import U64, Cxx, Local, Map, Opt, Vec, Bytes, binding, binds, header, needs


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

DECLARED
'''


def _bytes(tmp_path: pathlib.Path, declared: str) -> str:
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    unit = ir.ModuleModel.of(read(_declaration(tmp_path, BYTES_STORE.replace("DECLARED", declared))), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    emitter = nbemit.Emitter(model, unit)
    return "\n".join(
        [emitter.bind_function(unit.classes[0]), *(line for fn in unit.functions for line in emitter.free_function(fn))]
    )


def test_bytes_convert_with_no_body(tmp_path: pathlib.Path) -> None:
    """Bound by pointer, a string crossed as `str` where the
    declaration says `bytes`, and a `bytes` argument did not convert
    to one (nixidae/nixidae#711)."""
    emitted = _bytes(
        tmp_path,
        '''
    def read(self) -> Bytes:
        """Read."""

    def chunks(self) -> Vec[Bytes]:
        """Chunks."""

    def write(self, data: Bytes) -> None:
        """Write."""
''',
    )
    for line in ("return to_bytes(self.read());", "return to_bytes(self.chunks());", "self.write(from_bytes(data));"):
        assert line in emitted, emitted
    assert "&nix::Store::" not in emitted, emitted


@pytest.mark.parametrize(
    ("declared", "what"),
    [
        ('    def maybe(self) -> Opt[Bytes]:\n        """Maybe."""\n', "Store.maybe: return"),
        ('    def many(self, data: Vec[Bytes]) -> None:\n        """Many."""\n', "Store.many: parameter 'data'"),
        ('\n\n@binds("nix::put")\ndef put(data: Bytes) -> None:\n    """Put."""\n', "put: bound by name"),
    ],
)
def test_a_bytes_shape_nothing_converts_is_refused(tmp_path: pathlib.Path, declared: str, what: str) -> None:
    """Refused, not bound as the C++ spells it (nixidae/nixidae#711)."""
    with pytest.raises(TypeError, match=re.escape(what)):
        _bytes(tmp_path, declared)


# One bound class with one good method and two that refuse.
TWO_MISTAKES = '''"""One bound class with two refused methods."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, Cxx, I64, binding, header


@header(Local("nix/expr/value.hh"))
@binding(cxx="nix::Value", threading="affine", blocking=True)
class Twice:
    """A value, for a test that never compiles one."""

    def good(self, x: I64) -> I64:
        """Kept."""
        Cxx("return x;")

    def bad(self, y) -> I64:
        """No type on `y`."""
        Cxx("return y;")

    def worse(self, z) -> I64:
        """No type on `z`."""
        Cxx("return z;")
'''


def test_a_refused_declaration_is_refused_on_every_read(tmp_path: pathlib.Path) -> None:
    """A second read raises too, and does not hand back the class
    with the refused methods gone (nixidae/nixidae#869).

    The first read is the corpus read, which collects every refusal
    in the set. A collector that records and goes on lets the read
    return a partial `Module`, and the read cache keeps it."""
    from huggorm_dsl.corpus import Corpus
    from huggorm_dsl.read import DeclarationError, read

    path = _declaration(tmp_path, TWO_MISTAKES)
    with pytest.raises(DeclarationError, match=r"bad\(y\)"):
        Corpus(tmp_path, nanobind=("errs.py",)).read_all()
    with pytest.raises(DeclarationError, match=r"bad\(y\)"):
        read(path)


def test_every_refusal_in_a_file_is_reported_at_once(tmp_path: pathlib.Path) -> None:
    """Two mistakes in one file give two messages from one read."""
    from huggorm_dsl.read import DeclarationError, read

    with pytest.raises(DeclarationError, match="2 declaration errors") as caught:
        read(_declaration(tmp_path, TWO_MISTAKES))
    assert r"bad(y)" in str(caught.value)
    assert r"worse(z)" in str(caught.value)


@pytest.mark.parametrize("keyword", ['copy="view"', "width=32"])
def test_a_body_cxx_with_a_keyword_is_refused(tmp_path: pathlib.Path, keyword: str) -> None:
    """`copy` and `width` mean something on a type's `Cxx` only. In a
    body the reader read the text and dropped the keyword, in silence
    (nixidae/nixidae#870)."""
    from huggorm_dsl.read import DeclarationError, read

    source = CALLABLE.replace('Cxx("return arg;")', f'Cxx("return arg;", {keyword})').replace(
        '''
    def __len__(self) -> I64:
        """No emitter carries this one."""
        Cxx("return 0;")
''',
        "",
    )
    assert keyword in source
    assert "__len__" not in source
    with pytest.raises(DeclarationError, match="belong on a type"):
        read(_declaration(tmp_path, source))


HANDLE_HELD = '''"""A by-value Python handle, on a method and on a free function."""

from huggorm_dsl.declare import (
    Local,
    Map,
    Opt,
    Vec,
    Cxx, PyFunc, Str, binding, binds, blocks, header, instant)


@header(Local("nix/expr/eval.hh"))
@binding(cxx="nix::EvalState", threading="affine", blocking=True)
class Holder:
    """A class whose calls release the GIL unless a method says not."""

    {marker}
    def keep(self, name: Str, fn: PyFunc) -> None:
        """Keep `fn`."""
        Cxx("self.keep(name, fn);")


{free_marker}
@binds("nix::keep")
def keep(fn: PyFunc) -> None:
    """Keep `fn`."""
'''


@pytest.mark.parametrize(
    ("marker", "free_marker", "refused"),
    [
        ("", "", "Mark the method @instant"),
        ("@instant", "@blocks", "@blocks releases the GIL"),
    ],
)
def test_a_python_handle_on_a_call_that_releases_the_gil_is_refused(
    tmp_path: pathlib.Path, marker: str, free_marker: str, refused: str
) -> None:
    """nanobind aborts when a by-value `nb::object` changes its count
    without the GIL, and the binding compiles fine
    (nixidae/nixidae#872)."""
    from huggorm_dsl.read import DeclarationError, read

    source = HANDLE_HELD.replace("{marker}", marker).replace("{free_marker}", free_marker)
    with pytest.raises(DeclarationError, match=refused):
        read(_declaration(tmp_path, source))


def test_a_python_handle_on_a_call_that_keeps_the_gil_is_read(tmp_path: pathlib.Path) -> None:
    """`@instant` on the method, no `@blocks` on the function."""
    from huggorm_dsl.read import read

    source = HANDLE_HELD.replace("{marker}", "@instant").replace("{free_marker}", "")
    mod = read(_declaration(tmp_path, source))
    assert [m.name for m in mod.classes[0].methods] == ["keep"]
    assert [f.name for f in mod.functions] == ["keep"]


LEAF = '''"""One leaf type as a parameter and a return."""

from huggorm_dsl.declare import Local, Map, Opt, Vec, NAME, Cxx, binding, header, instant


@header(Local("nix/store/store-api.hh"))
@binding(cxx="nix::Store", threading="pool", blocking=False)
class Store:
    """A store."""

    @instant
    def echo(self, it: ALIAS) -> ALIAS:
        """It, back."""
        Cxx("return it;")
'''


@pytest.mark.parametrize(
    ("alias", "param", "value", "caster"),
    [
        ("Str", "const std::string &", "std::string", STRINGS),
        ("StrView", "std::string_view", "std::string_view", STRINGS),
        ("Bint", "bool", "bool", None),
        ("Bytes", "const nb::bytes &", "nb::bytes", None),
        ("U64", "std::uint64_t", "std::uint64_t", None),
        ("I64", "std::int64_t", "std::int64_t", None),
        ("F64", "double", "double", None),
        ("Path", "const std::filesystem::path &", "std::filesystem::path", "filesystem"),
        ("Duration", "std::chrono::microseconds", "std::chrono::microseconds", "chrono"),
        ("PyFunc", "nb::object", "nb::object", None),
    ],
)
def test_a_leaf_is_spelled_by_the_cxx_its_alias_carries(
    tmp_path: pathlib.Path, alias: str, param: str, value: str, caster: Caster | None
) -> None:
    """The alias states the whole C++ fact - spelling, caster and
    whether a parameter takes it by reference - so no emitter table
    can say otherwise. The expected spellings are written out, so an
    override keyed by the Python type fails here."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir

    unit = ir.ModuleModel.of(read(_declaration(tmp_path, LEAF.replace("ALIAS", alias).replace("NAME", alias))), "")
    echo = unit.classes[0].methods[0]
    assert (echo.params[0].cxx, echo.params[0].caster) == (param, caster)
    assert echo.returns is not None
    assert (echo.returns.cxx, echo.returns.caster) == (value, caster)


@pytest.mark.parametrize(
    ("alias", "include"),
    [
        ("Str", "#include <string>"),
        ("StrView", "#include <string_view>"),
        ("U64", "#include <cstdint>"),
        ("I64", "#include <cstdint>"),
        ("Path", "#include <filesystem>"),
        ("Duration", "#include <chrono>"),
        ("Thing", '#include "nix/util/thing.hh"'),
        ("Vec[Bint]", "#include <vector>"),
        ("Map[Str, Bint]", "#include <map>"),
        ("Opt[Bint]", "#include <optional>"),
    ],
)
def test_a_unit_includes_the_header_each_leaf_names(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, alias: str, include: str
) -> None:
    """The alias names its header and how it is included, so a unit
    includes what its signatures spell and no emitter picks one.
    `Thing` stands for a DSL type a Nix header declares."""
    import typing

    from huggorm_dsl import declare
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    monkeypatch.setattr(
        declare,
        "Thing",
        typing.Annotated[int, declare.Cxx("nix::Thing", includes=(declare.Local("nix/util/thing.hh"),))],
        raising=False,
    )
    name = alias.split("[")[-1].rstrip("]")
    unit = ir.ModuleModel.of(read(_declaration(tmp_path, LEAF.replace("ALIAS", alias).replace("NAME", name))), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    lines = nbemit.Emitter(model, unit).includes(unit.classes, ())
    assert lines.count(include) == 1, lines


def test_a_needed_header_is_included_as_its_kind_says(tmp_path: pathlib.Path) -> None:
    """`@needs(Std("x"))` renders `<x>` among the standard headers, and
    `Local("x")` renders `"x"` among the others (nixidae/nixidae#938)."""
    from huggorm_dsl.read import read
    from huggorm_gen import ir
    from huggorm_gen.cppgen import nbemit

    source = (
        LEAF.replace("ALIAS", "Bint")
        .replace("NAME", "Bint")
        .replace("header, instant", "header, instant, needs, Std")
        .replace("    @instant\n", '    @instant\n    @needs(Std("atomic"), Local("x/y.hh"))\n')
    )
    unit = ir.ModuleModel.of(read(_declaration(tmp_path, source)), "")
    model = ir.Model({c.name: c for c in unit.classes}, {}, {}, {}, ir.Errors("", {}), (unit,))
    lines = nbemit.Emitter(model, unit).includes(unit.classes, ())
    std, local = "#include <atomic>", '#include "x/y.hh"'
    assert lines.count(std) == 1 and lines.count(local) == 1, lines
    assert lines.index(std) < lines.index('#include "nix/store/store-api.hh"') < lines.index(local), lines


@pytest.mark.parametrize(
    "signature",
    [
        "def name(self) -> str:",
        "def take(self, flag: bool) -> None:",
        "def names(self) -> list[Str]:",
        "def take(self, it: Str | None) -> None:",
    ],
)
def test_a_signature_refuses_a_bare_builtin(tmp_path: pathlib.Path, signature: str) -> None:
    """A builtin says what Python sees and nothing about the C++, so a
    signature names a type from declare.py. A bare container around
    an alias is refused too: `Vec`, `Map` and `Opt` carry its C++."""
    from huggorm_dsl.read import DeclarationError, read

    source = LEAF.replace("ALIAS", "Str").replace("NAME", "Str").replace("def echo(self, it: Str) -> Str:", signature)
    with pytest.raises(DeclarationError, match="a bare builtin"):
        read(_declaration(tmp_path, source))
