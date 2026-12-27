"""Render the page with the terminal recordings of every project. nixidae/nixidae#2265.

    python demos.py PROJECTS.json SITE

It reads `<project>/demos.html` of the built site, so a recording that a project
adds to its own page appears here too.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from markupsafe import Markup
from render import environment
from selectolax.lexbor import LexborHTMLParser

if TYPE_CHECKING:
    from selectolax.lexbor import LexborNode


@dataclass(frozen=True, slots=True)
class Demo:
    title: str
    cast: str
    poster: str
    text: Markup


@dataclass(frozen=True, slots=True)
class Project:
    name: str
    tagline: str
    demos: list[Demo]


def read(section: LexborNode, project: str) -> Demo:
    title, figure = section.css_first("h2"), section.css_first(".nixidae-recording")
    cast = section.css_first("[data-cast]")
    if title is None or figure is None or cast is None:
        raise ValueError(f"{project}/demos.html: the section {section.attributes.get('id')} has no title or recording")
    for link in title.css(".headerlink"):
        link.decompose()
    for link in section.css("a[href]"):
        href = link.attributes["href"] or ""
        if not urlsplit(href).scheme:
            link.attrs["href"] = f"{project}/{href}"
    # The caption, then what the project's page says under the recording: the link to the guide.
    under = [node.html or "" for node in section.iter() if node.tag == "p"]
    caption = section.css_first("figcaption")
    text = "".join([*(node.html or "" for node in caption.css("p")), *under]) if caption is not None else ""
    return Demo(
        title.text().strip(),
        f"{project}/{cast.attributes['data-cast']}",
        cast.attributes["data-poster"] or "",
        Markup(text),  # noqa: S704 -- Sphinx wrote it
    )


def main() -> None:
    groups, site = json.loads(Path(sys.argv[1]).read_text())["groups"], Path(sys.argv[2])
    projects: list[Project] = []
    for project in (project for group in groups for project in group["projects"]):
        page = site / project["name"] / "demos.html"
        if page.exists():
            found = LexborHTMLParser(page.read_text()).css("article section section")
            demos = [read(section, project["name"]) for section in found]
            projects.append(Project(project["name"], project["tagline"], demos))
    if not projects:
        raise ValueError("no project has a page of demos")
    # Every site with a recording serves the same player.
    player = f"{projects[0].name}/_static/asciinema-player"
    page = environment().get_template("demos.html.j2")
    (site / "demos.html").write_text(page.render(root="./", projects=projects, player=player))


if __name__ == "__main__":
    main()
