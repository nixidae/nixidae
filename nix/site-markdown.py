"""Write the Markdown that agents read beside the built nixidae site. nixidae/nixidae#2263.

    python site-markdown.py write SITE PROJECTS.json
    python site-markdown.py check SITE

``write`` gives each page ``<page>.md``, each project ``llms.txt`` (its pages by
section, https://llmstxt.org) and ``llms-full.txt`` (those pages in one file),
and the root the same two for all projects. It links each page to its Markdown.

It reads the HTML and not the sources: there an option table, a command's flags
and an API page are directives that only Sphinx expands.

``check`` reads the written files alone. stdout: JSON, each page that no
``llms.txt`` leads to, each link with no file and each link that shows no text.
Exit 1 when there is one.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final
from urllib.parse import unquote, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser, LexborNode

if TYPE_CHECKING:
    from collections.abc import Iterator

SITE: Final = "https://nixidae.org/"
# Pages that Sphinx makes for a browser at the top of a site: an index and a search box.
BROWSER_ONLY: Final = frozenset({"genindex.html", "py-modindex.html", "search.html"})
# Highlighted source.
MODULES: Final = "_modules"
# One page for each Python module. The API page lists them, so `llms.txt` lists that page.
API: Final = "api/"
# The sections that do not say how a project works now.
NOT_LISTED: Final = "Not in the menu"
OPTIONAL: Final = ("Proposals", "Records", NOT_LISTED)
SUMMARY_LENGTH: Final = 240

INLINE: Final = frozenset(
    {"-text", "a", "abbr", "b", "br", "cite", "code", "em", "i", "img", "kbd", "label", "small", "span", "strong"}
    | {"sub", "sup", "time", "u", "var"}
)
SKIPPED: Final = frozenset({"-comment", "button", "input", "script", "style", "svg"})
# Classes of what only a browser shows.
CHROME: Final = frozenset({"headerlink", "viewcode-link", "nix-internal-toggle", "toctree-checkbox"})
HEADINGS: Final = {f"h{level}": level for level in range(1, 7)}
# Sphinx's name of a block with no language of its own.
PLAIN: Final = frozenset({"default", "none", "text"})


def classes(node: LexborNode) -> frozenset[str]:
    return frozenset((node.attributes.get("class") or "").split())


def children(node: LexborNode) -> Iterator[LexborNode]:
    for child in node.iter(include_text=True):
        if (child.tag or "") not in SKIPPED and not classes(child) & CHROME:
            yield child


def fenced(text: str, language: str = "") -> str:
    longest = max((len(run) for run in re.findall(r"`{3,}", text)), default=2)
    fence = "`" * (longest + 1)
    return f"{fence}{language}\n{text.rstrip()}\n{fence}"


def code(text: str) -> str:
    text = " ".join(text.split())
    if "`" not in text:
        return f"`{text}`"
    fence = "`" * (max(len(run) for run in re.findall(r"`+", text)) + 1)
    return f"{fence} {text} {fence}"


def indented(text: str, by: str = "  ") -> str:
    first, *rest = text.split("\n")
    return "\n".join([first, *(by + line if line else line for line in rest)])


@dataclass(frozen=True, slots=True)
class Renderer:
    """One page's HTML as Markdown. *url* is the page's own, *pages* every page that has a Markdown form."""

    url: str
    pages: frozenset[str]

    def link(self, href: str) -> str:
        """*href* as a whole URL, to the Markdown of a page of this site."""
        target = urlsplit(urljoin(self.url, href))
        if f"{target.scheme}://{target.netloc}/" != SITE:
            return target.geturl()
        path = target.path.lstrip("/")
        for page in (path, f"{path.rstrip('/')}/index.html"):
            if page in self.pages:
                return target._replace(path="/" + markdown_name(page)).geturl()
        return target.geturl()

    def inline(self, node: LexborNode) -> str:
        """The text of an inline node, on one line. A space at an end stays: the neighbour needs it."""
        tag = node.tag
        if tag == "-text":
            return re.sub(r"\s+", " ", node.text_content or "")
        if tag == "br":
            return " "
        if tag == "code":
            return code(node.text())
        if tag == "img":
            return f"![{node.attributes.get('alt') or ''}]({self.link(node.attributes.get('src') or '')})"
        text = "".join(self.inline(child) for child in children(node))
        if tag == "a" and text.strip():
            return f"[{text.strip()}]({self.link(node.attributes.get('href') or '')})"
        if tag in ("strong", "b") and text.strip():
            return f"**{text.strip()}**"
        if tag in ("em", "i") and text.strip():
            return f"*{text.strip()}*"
        return text

    def line(self, node: LexborNode) -> str:
        return " ".join("".join(self.inline(child) for child in children(node)).split())

    def blocks(self, node: LexborNode, level: int) -> list[str]:
        """The blocks in *node*. *level* is the heading that they are under."""
        out: list[str] = []
        run: list[str] = []

        def end_run() -> None:
            text = " ".join("".join(run).split())
            run.clear()
            if text:
                out.append(text)

        for child in children(node):
            tag = child.tag or ""
            if tag in INLINE:
                run.append(self.inline(child))
                continue
            end_run()
            if tag in HEADINGS:
                level = HEADINGS[tag]
                out.append(f"{'#' * level} {self.line(child)}")
            else:
                out.extend(self.block(child, level))
        end_run()
        return out

    def block(self, node: LexborNode, level: int) -> list[str]:
        tag, names = node.tag or "", classes(node)
        if tag == "p":
            text = self.line(node)
            return [f"**{text}**" if names & {"caption", "rubric"} else text] if text else []
        if tag in ("ul", "ol"):
            return [self.items(node, level)]
        if tag == "dl":
            return self.definitions(node, level, names)
        if tag == "table":
            return [self.table(node, level, names)]
        if tag == "pre":
            return [fenced(node.text())]
        if tag == "hr":
            return ["---"]
        if tag == "object":
            return self.graph(node)
        if tag == "figure" and "nixidae-recording" in names:
            return self.recording(node)
        if tag == "div":
            language = next((name.removeprefix("highlight-") for name in names if name.startswith("highlight-")), None)
            pre = node.css_first("pre")
            if language is not None and pre is not None:
                return [fenced(pre.text(), "" if language in PLAIN else language)]
        inner = self.blocks(node, level)
        if tag == "blockquote" or "admonition" in names:
            return ["\n".join(f"> {line}".rstrip() for line in "\n\n".join(inner).split("\n"))]
        return inner

    def items(self, node: LexborNode, level: int) -> str:
        out: list[str] = []
        for number, item in enumerate((child for child in children(node) if child.tag == "li"), 1):
            mark = f"{number}. " if node.tag == "ol" else "- "
            blocks = self.blocks(item, level)
            # A list right under its item's text needs no empty line between them.
            text = "".join(
                block if index == 0 else ("\n" if block.startswith(("- ", "1. ")) else "\n\n") + block
                for index, block in enumerate(blocks)
            )
            out.append(mark + indented(text, " " * len(mark)))
        return "\n".join(out)

    def definitions(self, node: LexborNode, level: int, names: frozenset[str]) -> list[str]:
        """An option or a Python object becomes a heading, so that a search finds it. The rest is a list."""
        is_object = bool(names & {"nix", "py"}) and "field-list" not in names
        under = min(level + 1, 6)
        out: list[str] = []
        terms: list[str] = []
        for child in children(node):
            if child.tag == "dt":
                terms.append(self.signature(child) if is_object else self.line(child))
            elif child.tag == "dd":
                blocks = self.blocks(child, under if is_object else level)
                if is_object:
                    out.append(f"{'#' * under} {terms[0]}")
                    out.extend(terms[1:])
                    out.extend(blocks)
                else:
                    term = ", ".join(terms).removesuffix(":")
                    # One paragraph goes behind its term; more go under it.
                    text = "\n\n".join(blocks)
                    out.append(f"- {term}:{' ' if blocks and is_paragraph(blocks[0]) else chr(10) * 2}" + text)
                    out[-1] = indented(out[-1]).rstrip()
                terms = []
        if is_object:
            return out
        return ["\n".join(out)] if out else []

    def signature(self, node: LexborNode) -> str:
        """``class pynixd.trust.Role(value)``, with the full name that a reader searches for."""
        name = node.css_first(".descname")
        badges = "".join(f" ({badge.text().strip()})" for badge in node.css(".nix-option-badge"))
        parts: list[str] = []
        for child in children(node):
            names = classes(child)
            if names & {"descclassname", "nix-option-badge"} or child.css_first(".viewcode-link") is not None:
                continue
            if "descname" in names:
                own = node.attributes.get("id") or ""
                parts.append(own if "py" in classes(node) and own.endswith(child.text().strip()) else child.text())
            else:
                parts.append(child.text())
        text = "".join(parts) if name is not None else node.text()
        text = " ".join(text.replace("→", "->").split())
        return code(re.sub(r",? \)", ")", text.replace("( ", "("))) + badges

    def table(self, node: LexborNode, level: int, names: frozenset[str]) -> str:
        rows = [[cell for cell in children(row) if cell.tag in ("td", "th")] for row in node.css("tr")]

        def cell(node: LexborNode) -> str:
            text = " ".join(" ".join(self.blocks(node, level)).split())
            return text.replace("|", "\\|")

        if "autosummary" in names:
            return "\n".join("- " + ": ".join(filter(None, map(cell, row))).replace("\\|", "|") for row in rows)
        width = max((len(row) for row in rows), default=0)
        lines = ["| " + " | ".join([*map(cell, row), *[""] * (width - len(row))]) + " |" for row in rows]
        if node.css_first("thead") is None:
            lines.insert(0, "| " + " | ".join([""] * width) + " |")
        lines.insert(1, "|" + " --- |" * width)
        return "\n".join(lines)

    def graph(self, node: LexborNode) -> list[str]:
        """Sphinx puts a graph's DOT source in the picture's fallback text. A node's URL repeats its `file`."""
        source = re.sub(r',\s*URL="[^"]*"|,\s*target="_blank"|,\s*tooltip="[^"]*"', "", node.text())
        return [fenced(source.strip(), "dot")]

    def recording(self, node: LexborNode) -> list[str]:
        caption = node.css_first("figcaption")
        cast = node.css_first("[data-cast]")
        text = self.line(caption) if caption is not None else ""
        where = self.link(cast.attributes.get("data-cast") or "") if cast is not None else ""
        return [f"[Terminal recording]({where}): {text}"]


def is_paragraph(block: str) -> bool:
    return not block.startswith(("- ", "1. ", "```", "| ", "> ", "#"))


def is_page(path: PurePosixPath) -> bool:
    """Whether *path*, ``<project>/<page>.html``, is a page of the docs."""
    _, *inside = path.parts
    return inside[0] != MODULES and not (len(inside) == 1 and inside[0] in BROWSER_ONLY)


def markdown_name(page: str) -> str:
    return page.removesuffix(".html") + ".md"


@dataclass(frozen=True, slots=True)
class Page:
    path: str
    title: str
    summary: str
    markdown: str


def summarise(blocks: list[str]) -> str:
    """The first paragraph, in whole sentences while they fit."""
    text = next((block for block in blocks if is_paragraph(block) and not block.startswith("**")), "")
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    if len(text) <= SUMMARY_LENGTH:
        return re.sub(r":$", ".", text)
    sentences = re.split(r"(?<=[.:?]) ", text)
    out = sentences[0]
    for sentence in sentences[1:]:
        if len(out) + 1 + len(sentence) > SUMMARY_LENGTH:
            break
        out += " " + sentence
    return re.sub(r":$", ".", out)


def render(root: Path, path: str, pages: frozenset[str]) -> Page | None:
    article = LexborHTMLParser((root / path).read_text()).css_first("article[role=main]")
    if article is None:
        return None
    blocks = Renderer(SITE + path, pages).blocks(article, 0)
    heading = next((index for index, block in enumerate(blocks) if block.startswith("# ")), None)
    if heading is None:
        raise ValueError(f"{path} has no title")
    title = blocks[heading].removeprefix("# ")
    return Page(path, title.replace("`", ""), summarise(blocks[heading + 1 :]), "\n\n".join(blocks[heading:]) + "\n")


@dataclass(frozen=True, slots=True)
class Section:
    caption: str
    pages: list[str] = field(default_factory=list)

    @property
    def optional(self) -> bool:
        return self.caption.startswith(OPTIONAL)


def sections(root: Path, project: str, pages: frozenset[str]) -> list[Section]:
    """The menu of a project's site: its captions, and the pages under each. Last, the pages it leaves out."""
    index = f"{project}/index.html"
    menu = LexborHTMLParser((root / index).read_text()).css_first(".sidebar-tree")
    out = [Section("Start", [index])]
    for node in menu.iter() if menu is not None else ():
        if node.tag == "p":
            caption = node.text().strip()
            if caption != out[-1].caption:
                out.append(Section(caption))
        elif node.tag == "ul":
            for link in node.css("a.reference.internal"):
                path = urlsplit(urljoin(SITE + index, link.attributes.get("href") or "")).path.lstrip("/")
                if not path.startswith(f"{project}/{API}") and path not in out[-1].pages and path != index:
                    out[-1].pages.append(path)
    listed = {path for section in out for path in section.pages}
    rest = {path for path in pages if path.startswith(f"{project}/") and not path.startswith(f"{project}/{API}")}
    out.append(Section(NOT_LISTED, sorted(rest - listed)))
    return [section for section in out if section.pages]


def with_origin(page: Page, project: str, section: Section | None) -> str:
    """*page* with the line that says where it is from, for a reader who opens it alone."""
    where = f'"{section.caption}"' if section is not None else '"API reference"'
    title, _, rest = page.markdown.partition("\n")
    return f"{title}\n\n> {where} in the [{project} docs]({SITE}{project}/llms.txt). HTML: {SITE}{page.path}\n{rest}"


def entry(page: Page, note: str = "") -> str:
    text = ". ".join(filter(None, [note, page.summary]))
    return f"- [{page.title}]({SITE}{markdown_name(page.path)})" + (f": {text}" if text else "")


@dataclass(frozen=True, slots=True)
class Project:
    name: str
    tagline: str
    blurb: str


def project_index(project: Project, menu: list[Section], pages: dict[str, Page]) -> str:
    name = project.name
    modules = sum(path.startswith(f"{name}/{API}") for path in pages)
    out = [f"# {name}", f"> {project.tagline} {project.blurb}".rstrip()]
    notes = [f"The pages below but the optional ones, in one file: {SITE}{name}/llms-full.txt"]
    if modules:
        listing = f"{name}/api.html" if f"{name}/api.html" in pages else f"{name}/index.html"
        notes.append(
            f"{modules} more pages, one for each Python module: {SITE}{name}/{API}MODULE.md. {SITE}{markdown_name(listing)} lists them."
        )
    out.append("\n".join(f"- {note}" for note in notes))
    for section in menu:
        if not section.optional:
            out += [f"## {section.caption}", "\n".join(entry(pages[path]) for path in section.pages)]
    optional = [entry(pages[path], section.caption) for section in menu if section.optional for path in section.pages]
    if optional:
        out += ["## Optional", "\n".join(optional)]
    return "\n\n".join(out) + "\n"


def link_markdown(html: str, page: str) -> str:
    """The page with a link to its Markdown, in the head for a program and in the footer for a reader."""
    name = PurePosixPath(markdown_name(page)).name
    index = f"{SITE}{page.split('/', 1)[0]}/llms.txt"
    head = f'<link rel="alternate" type="text/markdown" href="{name}">\n</head>'
    notice = '<p class="nixidae-notice">'
    foot = f'<p class="nixidae-notice"><a href="{name}">This page as Markdown</a>, and <a href="{index}">llms.txt</a> for agents.</p>\n'
    if html.count("</head>") != 1 or html.count(notice) != 1:
        raise ValueError(f"{page} has no single head and notice to put the link at")
    return html.replace("</head>", head).replace(notice, foot + notice)


def write(root: Path, groups: list[dict[str, object]]) -> None:
    projects = [
        Project(entry["name"], entry["tagline"], entry["blurb"])
        for group in groups
        for entry in group["projects"]  # type: ignore[attr-defined]  # JSON of nix/projects.nix
    ]
    projects.append(Project("repo", "The nixidae repository itself.", "Its binary cache, layout and docs rules."))
    paths = sorted(
        path.relative_to(root).as_posix()
        for project in projects
        for path in (root / project.name).rglob("*.html")
        if is_page(PurePosixPath(path.relative_to(root)))
    )
    known = frozenset(paths)
    with ProcessPoolExecutor() as pool:
        found = pool.map(render, [root] * len(paths), paths, [known] * len(paths), chunksize=16)
        pages = {page.path: page for page in found if page is not None}
    if missing := known - pages.keys():
        raise ValueError(f"pages with no article: {sorted(missing)}")

    everything: list[str] = []
    for project in projects:
        menu = sections(root, project.name, known)
        place = {path: section for section in menu for path in section.pages}
        whole: list[str] = []
        for path, page in pages.items():
            if path.startswith(f"{project.name}/"):
                section = place.get(path)
                text = with_origin(page, project.name, section)
                (root / markdown_name(path)).write_text(text)
                html = root / path
                html.write_text(link_markdown(html.read_text(), path))
        for section in menu:
            if not section.optional:
                whole += [with_origin(pages[path], project.name, section) for path in section.pages]
        (root / project.name / "llms.txt").write_text(project_index(project, menu, pages))
        text = "\n---\n\n".join(whole)
        (root / project.name / "llms-full.txt").write_text(text)
        everything.append(text)

    (root / "llms-full.txt").write_text("\n---\n\n".join(everything))
    (root / "llms.txt").write_text(root_index(groups, projects[-1]))


def root_index(groups: list[dict[str, object]], repo: Project) -> str:
    out = [
        "# nixidae",
        "> Nix from Python, and tools on top of it: a Nix CLI and daemon, dynamic derivations, NixOS tests with no "
        "KVM, and Kubernetes from Nix modules. All projects are in one repository, https://github.com/nixidae/nixidae.",
        "Open the file of one project. It lists the pages of that project by section.\n"
        "Every page of this site has a Markdown form: put `.md` in place of `.html`.\n"
        f"All projects in one file, which is very long: {SITE}llms-full.txt",
    ]
    for group in groups:
        lines = [
            f"- [{entry['name']}]({SITE}{entry['name']}/llms.txt): {entry['tagline']} {entry['blurb']}"
            for entry in group["projects"]  # type: ignore[attr-defined]  # JSON of nix/projects.nix
        ]
        out += [f"## {group['title']}", "\n".join(lines)]
    out += ["## Optional", f"- [{repo.name}]({SITE}{repo.name}/llms.txt): {repo.tagline} {repo.blurb}"]
    return "\n\n".join(out) + "\n"


LINK: Final = re.compile(re.escape(SITE) + r"[^\s)\]>`\"']*")


def local_links(text: str) -> set[str]:
    """The paths of this site that *text* links, with no example in a code block."""
    prose = re.sub(r"^\s*(`{3,}).*?^\s*\1$", "", text, flags=re.MULTILINE | re.DOTALL)
    prose = re.sub(r"`[^`\n]*`", "", prose)
    return {unquote(urlsplit(url.rstrip(".,:")).path).lstrip("/") for url in LINK.findall(prose)}


def empty_links(html: str) -> list[str]:
    """The links of a page that show nothing: MyST writes one for ``[](page.md#label)``."""
    main = LexborHTMLParser(html).css_first("[role=main], main, article")
    return [
        link.attributes["href"] or ""
        for link in (main.css("a[href]") if main else [])
        if not link.text(strip=True) and not link.css("img, svg") and not classes(link) & CHROME
    ]


def check(root: Path) -> list[dict[str, str]]:
    """What is wrong with the written files. It walks from the root ``llms.txt`` as a reader does."""
    report: list[dict[str, str]] = []
    seen: set[str] = set()
    waiting = ["llms.txt"]
    while waiting:
        name = waiting.pop()
        if name in seen:
            continue
        seen.add(name)
        for link in sorted(local_links((root / name).read_text())):
            target = root / link
            if "MODULE" in link:
                continue
            if not (target / "index.html").exists() and not target.is_file():
                report.append({"in": name, "link": link, "why": "no such file"})
            # A page of the API counts from the API reference, and any other one from `llms.txt` alone.
            elif link.endswith(("llms.txt", ".md")) and (name.endswith("llms.txt") or f"/{API}" in link):
                waiting.append(link)
    for html in root.glob("*/**/*.html"):
        path = html.relative_to(root)
        if not is_page(PurePosixPath(path)):
            continue
        if markdown_name(path.as_posix()) not in seen:
            report.append({"in": path.as_posix(), "link": "", "why": "no llms.txt leads to its Markdown"})
        for link in empty_links(html.read_text()):
            report.append({"in": path.as_posix(), "link": link, "why": "the link shows no text"})
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Write or check the Markdown of the built nixidae site.")
    parser.add_argument("action", choices=["write", "check"])
    parser.add_argument("site", type=Path)
    parser.add_argument("projects", type=Path, nargs="?", help="nix/projects.nix as JSON, for `write`")
    arguments = parser.parse_args()
    root = arguments.site.resolve()
    if arguments.action == "write":
        write(root, json.loads(arguments.projects.read_text())["groups"])
        return
    report = check(root)
    json.dump(report, sys.stdout, indent=2)
    print()
    sys.exit(1 if report else 0)


if __name__ == "__main__":
    main()
