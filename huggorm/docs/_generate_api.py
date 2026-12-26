"""Write the API reference pages, `docs/api/`, from the imported huggorm module.

conf.py runs this when the builder starts. `import huggorm` exports every
class and function flat, from modules that are mostly a nanobind extension,
so the pages group them by topic rather than by module. Each page is
autodoc's: a summary table, then each object with its signatures and
docstring, read from the module itself.
"""

from __future__ import annotations

import enum
import inspect
import re
import types
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

import huggorm

if TYPE_CHECKING:
    from sphinx.application import Sphinx

DOCS: Final = Path(__file__).resolve().parent
OUTPUT: Final = DOCS / "api"
PACKAGE: Final = "huggorm"


@dataclass(frozen=True, slots=True)
class Page:
    name: str
    title: str
    intro: str
    # Modules whose objects go on this page, by prefix of `__module__`.
    modules: tuple[str, ...]
    # The names a reader looks for first, in this order. The rest follow by name.
    lead: tuple[str, ...] = ()


PAGES: Final = (
    Page(
        "store",
        "Stores and store paths",
        "A store, the paths it holds, what it knows about them, and stores written in Python.",
        (
            "huggorm_bindings.store",
            "huggorm_bindings.store_reference",
            "huggorm_bindings.path",
            "huggorm_bindings.pathinfo",
            "huggorm_bindings.nar_info",
            "huggorm_bindings.content_address",
            "huggorm_bindings.hash",
            "huggorm_bindings.signature",
            "huggorm_bindings.realisation",
            "huggorm_bindings.gc",
            "huggorm_bindings.layered_store",
            "huggorm_bindings.source_accessor",
            "huggorm_bindings.file_contents",
            "huggorm_bindings.serialise",
            "huggorm_bindings.compression",
            "huggorm_bindings.tarfile",
            "huggorm_bindings.filetransfer",
            "huggorm_bindings.profiles",
            "huggorm_bindings.tree_shape",
            "huggorm_bindings.url",
            "huggorm.signature",
        ),
        ("Store", "StorePath", "PathInfo", "LayeredStore", "SourceAccessor"),
    ),
    Page(
        "eval",
        "Evaluation",
        "The evaluator, its values, flakes and fetchers.",
        (
            "huggorm_bindings.eval",
            "huggorm_bindings.flakeref",
            "huggorm_bindings.fetchers",
            "huggorm_bindings.registry",
            "huggorm_bindings.mount_input",
            "huggorm.warm",
            "huggorm.watch",
        ),
        ("EvalState", "Value"),
    ),
    Page(
        "build",
        "Derivations and builds",
        "Derivations, the paths a build makes, and what a build returns.",
        (
            "huggorm_bindings.derivation",
            "huggorm_bindings.derived_path",
            "huggorm_bindings.build_result",
            "huggorm_bindings.machines",
            "huggorm.devshell",
        ),
        ("Derivation", "BasicDerivation"),
    ),
    Page(
        "async",
        "Async, workers and remote sessions",
        "The async form of each class, and the sessions that run it in a worker process or on another host.",
        (
            "huggorm_generated",
            "huggorm.session",
            "huggorm.remote",
            "huggorm.launch",
            "huggorm.server",
            "huggorm.server_options",
            "huggorm.namespace",
            "huggorm.notify",
        ),
        ("AsyncSession", "AsyncStore", "AsyncEvalState", "AsyncValue"),
    ),
    Page(
        "logs",
        "Logs and errors",
        "What Nix logs while it works, and the errors it raises.",
        ("huggorm_bindings.log", "huggorm_bindings.terminal"),
    ),
    Page(
        "words",
        "Enumerations",
        "Nix's own words for modes, methods and algorithms, as string enums.",
        ("huggorm_bindings.words",),
    ),
)
# Public submodules whose names `import huggorm` does not export. `spawned` is in
# two of them, so each name keeps its module, and autodoc lists the members.
SUBMODULES: Final = ("huggorm.ssh", "huggorm.spawn", "huggorm.transport")
CONNECTIONS: Final = "connections"
OTHER: Final = Page(
    "other", "Type aliases and constants", "Unions the signatures name, and the constants the package exports.", ()
)


# A type in a signature, as the bindings print it: `huggorm_bindings.path.StorePath`.
QUALIFIED: Final = re.compile(r"\b(?:huggorm_bindings|huggorm_generated)(?:\.\w+)*\.(?=[A-Z_a-z]\w*\b)")


def _is_alias(obj: object) -> bool:
    return isinstance(obj, types.UnionType) or typing.get_origin(obj) is not None


def _page_of(obj: object) -> Page:
    module = getattr(obj, "__module__", "") or ""
    for page in PAGES:
        if any(module == prefix or module.startswith(prefix + ".") for prefix in page.modules):
            return page
    return OTHER


def _directive(name: str, obj: object) -> str:
    target = f"{PACKAGE}.{name}"
    if inspect.isclass(obj) and not _is_alias(obj):
        # An enum's members have no docstrings, and they are the point of it.
        undoc = "\n   :undoc-members:" if issubclass(obj, enum.Enum) else ""
        return f".. autoclass:: {target}\n   :members:\n   :show-inheritance:{undoc}\n"
    if callable(obj) and not _is_alias(obj):
        return f".. autofunction:: {target}\n"
    return f".. autodata:: {target}\n"


def _connections() -> str:
    title = "Servers and connections"
    sections = "\n".join(
        f"{module}\n{'-' * len(module)}\n\n"
        f".. automodule:: {module}\n   :members:\n   :member-order: bysource\n   :show-inheritance:\n"
        for module in SUBMODULES
    )
    return (
        f"{title}\n{'=' * len(title)}\n\n"
        "How a client starts a server and reaches it. "
        "Each module is imported by its own name, such as ``import huggorm.ssh``.\n\n"
        f"{sections}"
    )


def render() -> dict[str, str]:
    """Each page's name and reST text. Pure: it only reads the huggorm module."""
    placed: dict[Page, list[tuple[str, object]]] = {page: [] for page in (*PAGES, OTHER)}
    seen: set[int] = set()
    for name in sorted(n for n in dir(huggorm) if not n.startswith("_")):
        obj = getattr(huggorm, name)
        # A submodule is an attribute of the package once something imports it.
        # The public ones have a page of their own: `SUBMODULES`.
        if inspect.ismodule(obj):
            continue
        # One object under two names is described once.
        if id(obj) in seen and (inspect.isclass(obj) or callable(obj)):
            continue
        seen.add(id(obj))
        placed[OTHER if _is_alias(obj) else _page_of(obj)].append((name, obj))

    pages: dict[str, str] = {}
    for page, items in placed.items():
        if not items:
            continue

        def order(item: tuple[str, object], lead: tuple[str, ...] = page.lead) -> tuple[int, str]:
            return (lead.index(item[0]) if item[0] in lead else len(lead), item[0])

        ordered = sorted(items, key=order)
        table = "\n".join(f"   ~{PACKAGE}.{name}" for name, _ in ordered)
        entries = "\n".join(_directive(name, obj) for name, obj in ordered)
        pages[page.name] = (
            f"{page.title}\n{'=' * len(page.title)}\n\n{page.intro}\n\n"
            f".. autosummary::\n   :nosignatures:\n\n{table}\n\n{entries}"
        )
    pages[CONNECTIONS] = _connections()
    toc = "\n".join(f"   {name}" for name in pages)
    pages["index"] = (
        "API reference\n=============\n\n"
        "Everything ``import huggorm`` exports, and the submodules that start a server "
        "or connect to one, read from the modules themselves. "
        "A class that can wait, such as ``Store``, has an async form, ``AsyncStore``, "
        "with the same methods as coroutines.\n\n"
        f".. toctree::\n   :maxdepth: 1\n\n{toc}\n"
    )
    return pages


def generate() -> list[str]:
    """Write the pages and return their docnames."""
    OUTPUT.mkdir(exist_ok=True)
    for stale in OUTPUT.glob("*.md"):
        stale.unlink()
    pages = render()
    for name, text in pages.items():
        (OUTPUT / f"{name}.rst").write_text(text)
    return [f"api/{name}" for name in pages]


def short_signature(
    _app: Sphinx,
    _what: str,
    _name: str,
    _obj: object,
    _options: object,
    signature: str | None,
    return_annotation: str | None,
) -> tuple[str | None, str | None]:
    """Name each type as `huggorm` exports it, where its entry is, not by the binding module."""

    def short(text: str | None) -> str | None:
        return QUALIFIED.sub(f"{PACKAGE}.", text) if text else text

    return short(signature), short(return_annotation)
