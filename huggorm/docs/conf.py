from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

_DOCS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DOCS_DIR))
sys.path.insert(0, str(_DOCS_DIR.parent / "nix" / "shared"))

from _generate_api import generate as _generate_api, short_signature  # noqa: E402, I001 -- sys.path must be extended first
from sphinx_shared import (  # noqa: E402 -- sys.path must be extended first
    author as author,
    exclude_patterns as exclude_patterns,
    extensions as extensions,
    html_theme as html_theme,
    intersphinx_mapping as intersphinx_mapping,
    myst_enable_extensions as myst_enable_extensions,
    smartquotes as smartquotes,
    templates_path as templates_path,
)

if TYPE_CHECKING:
    from sphinx.application import Sphinx

project = "huggorm"


def _on_builder_inited(app: Sphinx) -> None:
    # The pages have no file in the repository to edit.
    app.config.nixidae_generated = [*app.config.nixidae_generated, *_generate_api()]


def setup(app: Sphinx) -> None:
    app.connect("builder-inited", _on_builder_inited)
    app.connect("autodoc-process-signature", short_signature)
