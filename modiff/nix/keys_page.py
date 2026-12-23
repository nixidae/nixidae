"""Prints the site's page of keys and marks, from the texts the help dialog shows."""

from __future__ import annotations

from collections.abc import Iterable

from textual.binding import Binding
from textual.keys import format_key

from modiff.app import BROWSED_MARK, DRV_HELP, DRV_MARK, EDITED_MARK, KIND_HELP, MARK, NAVIGATION, ModiffApp


def table(head: tuple[str, str], rows: Iterable[tuple[str, str]]) -> str:
    return "\n".join(f"| {a} | {b} |" for a, b in [head, ("---", "---"), *rows])


def main() -> None:
    keys = [(f"`{format_key(b.key)}`", b.tooltip) for b in ModiffApp.BINDINGS if isinstance(b, Binding)]
    navigation = [(" ".join(f"`{key}`" for key in name.split()), does) for name, does in NAVIGATION]
    marks = [
        (f"`{EDITED_MARK.strip()}`", "an option an edit sets"),
        (f"`{BROWSED_MARK.strip()}`", "the option found with `/`"),
        *((f"`{mark}`", KIND_HELP[kind]) for kind, mark in MARK.items()),
        ("`«thunk»`", "a value nothing evaluated: Nix is lazy"),
        ("`«failed»`", "a value whose evaluation threw an error"),
    ]
    derivations = [(f"`{mark}` {kind}", DRV_HELP[kind]) for kind, mark in DRV_MARK.items()]
    print(
        "# Keys and marks",
        "The `?` key shows the same in modiff.",
        "## Keys",
        table(("Key", "Does"), [*keys, *navigation]),
        "## Marks in the cascade",
        table(("Mark", "Means"), marks),
        "A number after a mark counts the changes of that kind under the option.",
        "## Marks on a derivation",
        table(("Mark", "Means"), derivations),
        "`+N inputs` after an added or removed derivation counts the inputs that came or went with it. "
        "`enter` opens them.",
        sep="\n\n",
    )


if __name__ == "__main__":
    main()
