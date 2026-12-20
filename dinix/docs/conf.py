"""Sphinx configuration for the dinix documentation site.

MyST for Markdown and furo for the theme, the pair solid-kubernetes uses. The
source tree is assembled by docs/site.nix, not checked in: the guide is the
repository README, and the option page is rendered from options.nix itself.

The build runs with ``-W``, so a broken relative link fails it. That is why
``suppress_warnings`` is empty.
"""

from __future__ import annotations

import sys
from pathlib import Path

# site.nix copies nix/shared/ beside docs/. nixidae_sphinx gives the site the
# nixidae look and link previews.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "nix" / "shared"))

project = "dinix"
copyright = "2026, Carl Andersson"
author = "Carl Andersson"

extensions = ["myst_parser", "nixidae_sphinx"]

myst_enable_extensions = [
    "colon_fence",
    "deflist",
]

# The guide links its own headings, as GitHub renders them.
myst_heading_anchors = 3

exclude_patterns = ["_build"]

suppress_warnings = []

html_theme = "furo"

# site.nix assembles every page: three from files elsewhere in dinix, and the
# option page from options.nix.
nixidae_sources = {
    "index": "dinix/README.md",
    "PORTING": "dinix/PORTING.md",
    "examples": "dinix/examples/README.md",
}
nixidae_generated = ["options"]

# The prose uses `--` as an em dash, and the option text is code. Neither
# should be prettified.
smartquotes = False
