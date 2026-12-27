"""Render the nixidae.org landing page and its 404 page.

    python render.py PROJECTS.json OUT

PROJECTS.json is `nix/projects.nix`, already narrowed to the projects whose
docs the site holds.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

HERE = Path(__file__).resolve().parent


def environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(HERE),
        autoescape=select_autoescape(["j2"]),
        undefined=StrictUndefined,
    )


def main() -> None:
    projects, out = Path(sys.argv[1]), Path(sys.argv[2])
    env = environment()
    data = json.loads(projects.read_text())
    out.mkdir(parents=True, exist_ok=True)
    # Relative on the landing page, so it works at any base URL. Absolute on
    # the 404 page, which GitHub serves at whatever depth was asked for.
    (out / "index.html").write_text(env.get_template("index.html.j2").render(root="", **data))
    (out / "404.html").write_text(env.get_template("404.html.j2").render(root="/", **data))
    shutil.copy(HERE / "style.css", out / "style.css")


if __name__ == "__main__":
    main()
