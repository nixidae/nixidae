"""Is every CI ``uses:`` reference pinned to a 40-hex commit SHA?

A workflow runs third-party actions with the repository's secrets
(``CACHIX_AUTH_TOKEN``, ``PYNIXD_BUILDER_KEY``, ``JOSH_EXPORT_TOKEN``). A
mutable ref -- a branch or a floating tag -- lets the action's owner change
what runs under those secrets. A commit SHA cannot move. nixidae/security#43.

It reads two places:

- the committed workflows (``WORKFLOWS=directory``), the YAML GitHub runs;
- each source's Nix (``NAME=directory``), where a ``uses =`` literal can name
  an action that no workflow renders yet.

A ``./`` local action and a ``docker://`` image are not pinned this way, so it
skips them.

    ci-pins.py WORKFLOWS=directory NAME=directory...
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Final

# owner/name@ref in a Nix string: uses = "actions/checkout@ref".
USES_NIX: Final = re.compile(r'uses\s*=\s*"([^"\s@]+@[^"\s]+)"')
# owner/name@ref after a YAML `uses:` key, to the first space or comment.
USES_YAML: Final = re.compile(r'\buses:\s*"?([^"\s@]+@[^"\s]+)')
SHA: Final = re.compile(r"[0-9a-f]{40}")


def ref_of(spec: str) -> str:
    """The ref after the last ``@`` of ``owner/name@ref``."""
    return spec.rsplit("@", 1)[1]


def pinned_by_sha(spec: str) -> bool:
    """A remote action pinned by SHA, not a local or a docker action."""
    if "://" in spec or spec.startswith("./"):
        return True
    return SHA.fullmatch(ref_of(spec)) is not None


def scan(text: str, pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    """The ``(line, spec)`` of each unpinned reference in *text*."""
    problems: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        problems += [(number, spec) for spec in pattern.findall(line) if not pinned_by_sha(spec)]
    return problems


def count(text: str, pattern: re.Pattern[str]) -> int:
    return sum(len(pattern.findall(line)) for line in text.splitlines())


def main() -> None:
    arguments = dict(argument.split("=", 1) for argument in sys.argv[1:])
    workflows = Path(arguments.pop("WORKFLOWS"))
    problems: list[str] = []
    seen = 0

    for yml in sorted(p for p in workflows.iterdir() if p.suffix in {".yml", ".yaml"}):
        text = yml.read_text()
        seen += count(text, USES_YAML)
        problems += [
            f".github/workflows/{yml.name}:{number} uses {spec}: ref is not a 40-hex SHA"
            for number, spec in scan(text, USES_YAML)
        ]

    for name, directory in sorted(arguments.items()):
        root = Path(directory)
        for nix in sorted(root.rglob("*.nix")):
            text = nix.read_text()
            seen += count(text, USES_NIX)
            problems += [
                f"{name}/{nix.relative_to(root)}:{number} uses {spec}: ref is not a 40-hex SHA"
                for number, spec in scan(text, USES_NIX)
            ]

    if seen == 0:
        sys.exit("read no `uses:` references: the check reads nothing")
    if problems:
        sys.exit(
            "\n".join(problems)
            + f"\n\n{len(problems)} unpinned of {seen}. Pin each to a commit SHA (nixidae/security#43)."
        )
    print(f"ok: {seen} CI action references, all SHA-pinned")


if __name__ == "__main__":
    main()
