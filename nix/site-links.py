"""Check the links of the built nixidae site. nixidae/nixidae#1984.

    python site-links.py SITE                     # links inside the site
    python site-links.py SITE --external --tree . # links out of it

The first form reads files alone, so `docs.default` runs it in its build. The
second needs the network, so `.github/workflows/links.yml` runs it on a
schedule. A link to a file of nixidae/nixidae is looked up in `--tree`.

stdout: JSON, each broken link with pages that hold it. Exit 1 when there is
one. A server that refuses a robot (401, 403, 429) proves nothing: that link
goes to stderr and does not fail the run.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from urllib.parse import unquote, urlsplit

import anyio
import httpx
from selectolax.lexbor import LexborHTMLParser

HOST: Final = "nixidae.org"
TREE: Final = ("https://github.com/nixidae/nixidae/blob/main/", "https://github.com/nixidae/nixidae/edit/main/")
SHOWN: Final = 5
REFUSED: Final = frozenset({401, 403, 429, 999})
REQUESTS: Final = 8
SECONDS: Final = 30


@dataclass(frozen=True, slots=True)
class Page:
    path: Path
    ids: frozenset[str]
    links: frozenset[str]


def read(path: Path) -> Page:
    tree = LexborHTMLParser(path.read_text())
    ids = {node.attributes["id"] or "" for node in tree.css("[id]")}
    links = {node.attributes["href"] or "" for node in tree.css("a[href]")}
    return Page(path, frozenset(ids), frozenset(links))


def is_external(href: str) -> bool:
    url = urlsplit(href)
    return bool(url.scheme) and url.netloc != HOST


def resolves(href: str, page: Page, root: Path, pages: dict[Path, Page]) -> bool:
    url = urlsplit(href)
    path = unquote(url.path)
    if url.netloc or path.startswith("/"):
        target = root / path.lstrip("/")
    else:
        target = page.path.parent / path if path else page.path
    target = target.resolve()
    if target.is_dir():
        target /= "index.html"
    fragment = unquote(url.fragment)
    if fragment and target in pages:
        return fragment in pages[target].ids
    return target.exists()


def in_tree(href: str, tree: Path) -> bool:
    path = href.removeprefix(TREE[0]).removeprefix(TREE[1])
    return (tree / unquote(urlsplit(path).path)).exists()


async def broken_external(hrefs: list[str], tree: Path) -> dict[str, str]:
    broken: dict[str, str] = {}
    slots = anyio.CapacityLimiter(REQUESTS)

    async def ask(client: httpx.AsyncClient, href: str) -> None:
        async with slots:
            try:
                answer = await client.get(href)
            except httpx.HTTPError as error:
                broken[href] = f"{type(error).__name__}: {error}"
                return
        if answer.status_code in REFUSED:
            print(f"not checked, {answer.status_code}: {href}", file=sys.stderr)
        elif answer.is_error:
            broken[href] = str(answer.status_code)

    asked: list[str] = []
    for href in hrefs:
        if not href.startswith(TREE):
            asked.append(href)
        elif not in_tree(href, tree):
            broken[href] = "not in the tree"
    # One request for each page, not for each of its anchors.
    urls = sorted({href.partition("#")[0] for href in asked if href.startswith("http")})
    async with (
        httpx.AsyncClient(follow_redirects=True, timeout=SECONDS, headers={"User-Agent": "link-check"}) as client,
        anyio.create_task_group() as group,
    ):
        for url in urls:
            group.start_soon(ask, client, url)
    return broken


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the links of the built nixidae site.")
    parser.add_argument("site", type=Path)
    parser.add_argument("--external", action="store_true", help="check the links out of the site instead")
    parser.add_argument("--tree", type=Path, default=Path(), help="a checkout of nixidae/nixidae")
    arguments = parser.parse_args()
    root = arguments.site.resolve()
    with ProcessPoolExecutor() as pool:
        pages = {page.path: page for page in pool.map(read, sorted(root.rglob("*.html")), chunksize=16)}
    if not pages:
        sys.exit(f"{root} holds no page")

    holders: dict[str, list[str]] = defaultdict(list)
    broken: dict[str, str] = {}
    for page in pages.values():
        for href in page.links:
            if is_external(href) != arguments.external:
                continue
            if arguments.external or not resolves(href, page, root, pages):
                holders[href].append(str(page.path.relative_to(root)))
    if arguments.external:
        broken = anyio.run(broken_external, sorted(holders), arguments.tree)
    else:
        broken = dict.fromkeys(holders, "no such page or anchor")

    def pages_with(href: str) -> list[str]:
        return sorted({page for held, found in holders.items() if held.partition("#")[0] == href for page in found})

    report = [
        {"link": href, "why": why, "pages": sorted(holders[href] if href in holders else pages_with(href))[:SHOWN]}
        for href, why in sorted(broken.items())
    ]
    json.dump(report, sys.stdout, indent=2)
    print()
    sys.exit(1 if report else 0)


if __name__ == "__main__":
    main()
