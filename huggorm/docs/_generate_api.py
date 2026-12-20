"""Write the API reference pages, `docs/api/`, from the imported huggorm module.

conf.py runs this when the builder starts. It reads what `import huggorm`
exports, not the source, because most of it is a nanobind extension with no
Python source to read. Each docstring is Markdown, so a page is MyST: Python
domain directives whose bodies are the docstrings as written. autodoc would
read them as reStructuredText.
"""

from __future__ import annotations

import enum
import inspect
import re
import textwrap
import types
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import huggorm

DOCS: Final = Path(__file__).resolve().parent
OUTPUT: Final = DOCS / "api"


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
OTHER: Final = Page(
    "other", "Type aliases and constants", "Unions the signatures name, and the constants the package exports.", ()
)

# A type in a signature, as the bindings print it, and as the page shows it.
QUALIFIED: Final = re.compile(r"\b(?:huggorm_bindings|huggorm_generated|huggorm)(?:\.\w+)*\.(?=[A-Z_a-z])")
# `collections.abc.Sequence` reads as `Sequence`.
STDLIB: Final = re.compile(r"\b(?:collections\.abc|typing)\.")


def _short(text: str) -> str:
    return STDLIB.sub("", QUALIFIED.sub("", text))


def _split_doc(name: str, doc: str) -> tuple[list[str], str]:
    """nanobind starts a docstring with one signature line per overload."""
    lines = doc.splitlines()
    signatures: list[str] = []
    while lines and lines[0].startswith(f"{name}("):
        signatures.append(lines.pop(0)[len(name) :])
    return signatures, textwrap.dedent("\n".join(lines)).strip()


def _python_signature(obj: object) -> str:
    try:
        return str(inspect.signature(obj))  # type: ignore[arg-type]  # inspect accepts any callable
    except (TypeError, ValueError):
        return "(...)"


def _drop_self(signature: str) -> str:
    return re.sub(r"^\(self(?:, |\))", lambda m: "(" if m.group(0).endswith(", ") else "()", signature)


def _directive(depth: int, kind: str, head: str, options: dict[str, str], body: str, children: list[str]) -> str:
    fence = ":" * (3 + depth)
    lines = [f"{fence}{{py:{kind}}} {head}"]
    lines += [f":{key}: {value}" for key, value in options.items()]
    lines.append("")
    if body:
        lines += [body, ""]
    lines += children
    lines.append(fence)
    return "\n".join(lines) + "\n"


def _callable(name: str, obj: object, kind: str, depth: int, options: dict[str, str]) -> str:
    signatures, body = _split_doc(name, inspect.getdoc(obj) or "")
    if not signatures:
        signatures = [_python_signature(obj)]
    if kind == "method":
        signatures = [_drop_self(s) for s in signatures]
    head = "\n".join(f"{name}{_short(s)}" for s in signatures)
    return _directive(depth, kind, head, options, body, [])


def _members(cls: type, depth: int) -> list[str]:
    out: list[str] = []
    if issubclass(cls, enum.Enum):
        for member in cls:
            out.append(_directive(depth, "attribute", member.name, {"value": repr(member.value)}, "", []))
        return out
    for name, raw in cls.__dict__.items():
        if name.startswith("_"):
            continue
        value = getattr(cls, name, raw)
        if isinstance(raw, (staticmethod, classmethod)):
            out.append(_callable(name, value, "method", depth, {raw.__class__.__name__: ""}))
        elif isinstance(raw, property) or type(raw).__name__ in {"nb_property", "getset_descriptor"}:
            out.append(_directive(depth, "property", name, {}, inspect.getdoc(raw) or "", []))
        elif callable(value):
            out.append(_callable(name, value, "method", depth, {}))
    return out


VALUE_LIMIT: Final = 160


def _is_alias(obj: object) -> bool:
    return isinstance(obj, types.UnionType) or typing.get_origin(obj) is not None


def _entry(name: str, obj: object) -> str:
    options = {"module": "huggorm"}
    if _is_alias(obj):
        return _directive(0, "data", name, {**options, "value": _short(repr(obj))}, "A type alias.", [])
    if inspect.isclass(obj):
        _, body = _split_doc(name, inspect.getdoc(obj) or "")
        bases = [b.__name__ for b in obj.__bases__ if b is not object and not b.__name__.startswith("nb_")]
        head = f"{name}({', '.join(bases)})" if bases else name
        return _directive(1, "class", head, options, body, _members(obj, 0))
    if callable(obj):
        return _callable(name, obj, "function", 0, options)
    value = _short(repr(obj))
    if len(value) > VALUE_LIMIT:
        value = value[:VALUE_LIMIT] + "…"
    return _directive(0, "data", name, {**options, "value": value}, "", [])


def _page_of(obj: object) -> Page:
    module = getattr(obj, "__module__", "") or ""
    for page in PAGES:
        if any(module == prefix or module.startswith(prefix + ".") for prefix in page.modules):
            return page
    return OTHER


def render() -> dict[str, str]:
    """Each page's name and text. Pure: it only reads the huggorm module."""
    placed: dict[Page, list[tuple[str, object]]] = {page: [] for page in (*PAGES, OTHER)}
    seen: set[int] = set()
    for name in sorted(n for n in dir(huggorm) if not n.startswith("_")):
        obj = getattr(huggorm, name)
        # A submodule is an attribute of the package, not part of its API.
        if inspect.ismodule(obj):
            continue
        # One object under two names is described once.
        if id(obj) in seen and (inspect.isclass(obj) or callable(obj)):
            continue
        seen.add(id(obj))
        page = OTHER if _is_alias(obj) else _page_of(obj)
        placed[page].append((name, obj))

    entries: dict[Page, list[str]] = {}
    for page, items in placed.items():

        def order(item: tuple[str, object], lead: tuple[str, ...] = page.lead) -> tuple[int, str]:
            name = item[0]
            return (lead.index(name) if name in lead else len(lead), name)

        entries[page] = [_entry(name, obj) for name, obj in sorted(items, key=order)]

    pages: dict[str, str] = {}
    toc: list[str] = []
    for page, items in entries.items():
        if not items:
            continue
        toc.append(page.name)
        pages[page.name] = f"# {page.title}\n\n{page.intro}\n\n" + "\n".join(items)
    pages["index"] = (
        "# API reference\n\n"
        "Everything `import huggorm` exports, read from the module itself. "
        "Each class has an async form, `Async<Name>`, with the same methods as coroutines.\n\n"
        "```{toctree}\n:maxdepth: 1\n\n" + "\n".join(toc) + "\n```\n"
    )
    return pages


def generate() -> list[str]:
    """Write the pages and return their docnames."""
    OUTPUT.mkdir(exist_ok=True)
    pages = render()
    for name, text in pages.items():
        (OUTPUT / f"{name}.md").write_text(text)
    return [f"api/{name}" for name in pages]
