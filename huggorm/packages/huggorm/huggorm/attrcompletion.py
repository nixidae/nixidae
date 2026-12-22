"""The attribute paths a caller pressing Tab could mean, as ``nix`` lists them.

``SourceExprCommand::completeInstallable`` of ``installables.cc`` has two
rules, and they disagree:

- ``--file`` splits on the last literal dot and hands the left half back as
  typed, so ``packages."a.b".he`` keeps its quotation marks.
- a flake parses the whole path with ``parseAttrPath`` and rebuilds each
  candidate from the names it found, so the quotation marks are gone.

So there are two functions. Neither has a budget: a caller that completes
on a keypress gives up on its own clock.

A candidate is a path Nix can parse back, and in ``nix`` it is not. Both
branches of ``nix`` offer a name as it is, so ``"a.b"`` came back as ``a.b``, the
path ``a`` then ``b``. Here each dot inside a name is quoted, ``a"."b``; see
:func:`_spelled`. A name that is empty or holds ``"`` is not offered:
``parseAttrPath`` has no escape, and ``""`` selects the value itself, so no path
reaches either.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from huggorm.attrpath import AttrPathNotFoundError, parse_attr_path, select_attr_path

if TYPE_CHECKING:
    from huggorm.attrpath import AttrPathSearch
    from huggorm_generated import AsyncEvalState, AsyncValue


async def _attr_names(state: AsyncEvalState, value: AsyncValue) -> tuple[str, ...]:
    """The names of *value*, or none: Nix guards with ``v2.type() == nAttrs``."""
    await state.force(value)
    if await value.type_name() != "attrs":
        return ()
    return tuple(await value.names())


def _split_typed(text: str) -> tuple[str, str]:
    """*text* cut after its last dot outside quotation marks: the finished part, and the component being typed."""
    quoted = False
    cut = 0
    for index, char in enumerate(text):
        if char == '"':
            quoted = not quoted
        elif char == "." and not quoted:
            cut = index + 1
    return text[:cut], text[cut:]


def _typed_name(component: str) -> tuple[str, bool]:
    """The name a component being typed starts, and whether it opens with a quote.

    ``parseAttrPath`` toggles quoting at each ``"``, so the name is the component
    with every quotation mark removed: ``with"."d`` and ``"with.d`` both start
    ``with.dot``.
    """
    return component.replace('"', ""), component.startswith('"')


def _spelled(name: str, *, quoted: bool = False) -> str:
    """*name* as a path component that starts with what the caller typed.

    A component the caller opened with a quote stays one quoted word. Any
    other quotes each dot alone, ``with"."dot``: ``parseAttrPath`` reads the same
    name, and the candidate starts with the unquoted ``with`` the caller typed.
    zsh and fish keep only a candidate that does.
    """
    return f'"{name}"' if quoted else name.replace(".", '"."')


def _selectable(name: str) -> bool:
    """Whether some path reaches *name*; see the module docstring."""
    return bool(name) and '"' not in name


async def complete_file_attr_path(state: AsyncEvalState, root: AsyncValue, prefix: str) -> list[str]:
    """The paths of *root* that *prefix* could mean: the ``--file`` branch.

    *root* is the file's value, already auto-called. A candidate is the
    whole path, because a shell replaces the whole word under the cursor.
    The finished part stays as the caller typed it.
    """
    lead, component = _split_typed(prefix)
    try:
        value = await select_attr_path(state, root, parse_attr_path(lead)) if lead else root
    except AttrPathNotFoundError:
        return []
    typed, quoted = _typed_name(component)
    # Sorted and unique: Nix collects into the `std::set` of `Completions`.
    names = await _attr_names(state, value)
    return sorted(
        {f"{lead}{_spelled(name, quoted=quoted)}" for name in names if _selectable(name) and name.startswith(typed)}
    )


async def complete_flake_fragment(
    state: AsyncEvalState, outputs: AsyncValue, search: AttrPathSearch, fragment: str
) -> list[str]:
    """The fragments *fragment* could mean: ``completeFlakeRefWithFragment``.

    *outputs* is the locked flake's output set. The answer is the union
    over every prefix of *search* and the top of the flake, each with its
    prefix removed. A leading ``.`` clears the prefixes and stays on each
    candidate. An empty fragment offers itself when a default of *search*
    resolves, because the caller may stop typing there.

    The finished part stays as the caller typed it, as in the ``--file``
    branch. ``nix`` rebuilds it from the names, which drops the quotes.
    """
    root_mark = ""
    if fragment.startswith("."):
        fragment = fragment[1:]
        root_mark = "."
    prefixes = ("",) if root_mark else (*search.prefixes, "")
    head, component = _split_typed(fragment)
    typed, quoted = _typed_name(component)

    found: list[str] = []
    for prefix in prefixes:
        try:
            value = await select_attr_path(state, outputs, parse_attr_path(f"{prefix}{head}"))
        except AttrPathNotFoundError:
            continue
        names = await _attr_names(state, value)
        found.extend(
            f"{root_mark}{head}{_spelled(name, quoted=quoted)}"
            for name in names
            if _selectable(name) and name.startswith(typed)
        )

    if not fragment:
        for default in search.defaults:
            try:
                await select_attr_path(state, outputs, parse_attr_path(default))
            except AttrPathNotFoundError:
                continue
            found.append(root_mark)
            break

    return sorted(set(found))
