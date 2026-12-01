"""The client half of the remote-evaluation test (nixidae/nixidae#738).

Runs on the client guest. Opens SSH to the server, starts
`huggorm.server --stdio --experimental-callbacks` there, mounts ROOT on
the server's EvalState and evaluates `default.nix` from it. Prints one
JSON document: the values, the reads per hook and the timings.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import json
import pathlib
import posixpath
import sys
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

import anyio
import asyncssh

from huggorm import ServerOptions, remote, show, ssh
from huggorm.session import AsyncSession
from huggorm_bindings import (
    FileContents,
    FileType,
    Input,
    SourceAccessor,
    Stat,
    Store,
    StorePath,
    filesystem_accessor,
    input_from_attrs,
    load_config,
)
from huggorm_generated import AsyncEvalState, AsyncStore

# Hashing needs no store: the client computes the mount's store path itself.
DUMMY = "dummy://?read-only=false"


def visible(files: Iterable[str]) -> frozenset[str]:
    """Each file, as a path in the tree (`/a/b`), and every directory above it."""
    shown = {"/"}
    for name in files:
        path = posixpath.join("/", name)
        while path not in shown:
            shown.add(path)
            path = posixpath.dirname(path)
    return frozenset(shown)


class Counted(SourceAccessor):
    """`below`, with the calls to each hook counted."""

    def __init__(self, below: SourceAccessor) -> None:
        super().__init__(below)
        self.calls: collections.Counter[str] = collections.Counter()
        self.hidden_asked: set[str] = set()
        # Each call in the order it came: the hook, the path, the bytes read.
        self.trace: list[tuple[str, str, int]] = []

    def maybe_lstat(self, path: str) -> Stat | None:
        self.calls["maybe_lstat"] += 1
        self.trace.append(("maybe_lstat", path, 0))
        return super().maybe_lstat(path)

    def read_directory(self, path: str) -> dict[str, FileType | None]:
        self.calls["read_directory"] += 1
        self.trace.append(("read_directory", path, 0))
        return super().read_directory(path)

    def read_link(self, path: str) -> str:
        self.calls["read_link"] += 1
        self.trace.append(("read_link", path, 0))
        return super().read_link(path)

    def read_file(self, path: str) -> bytes:
        self.calls["read_file"] += 1
        data = super().read_file(path)
        self.trace.append(("read_file", path, len(data)))
        return data

    def read_files(self, paths: list[str]) -> list[bytes]:
        """One call, as the server sees it: the files come from below,
        not through `read_file`."""
        self.calls["read_files"] += 1
        contents = [SourceAccessor.read_file(self, path) for path in paths]
        self.trace += [("read_files", path, len(data)) for path, data in zip(paths, contents, strict=True)]
        return contents


class Tracked(SourceAccessor):
    """`filesystem_accessor(root)` cut down to `shown`, or all of it when
    `shown` is None. Counts the calls to each hook."""

    def __init__(self, root: pathlib.Path, shown: frozenset[str] | None) -> None:
        super().__init__(filesystem_accessor(root))
        self.shown = shown
        self.calls: collections.Counter[str] = collections.Counter()
        self.hidden_asked: set[str] = set()

    def _shows(self, path: str) -> bool:
        if self.shown is None or path in self.shown:
            return True
        self.hidden_asked.add(path)
        return False

    def maybe_lstat(self, path: str) -> Stat | None:
        self.calls["maybe_lstat"] += 1
        return super().maybe_lstat(path) if self._shows(path) else None

    def read_directory(self, path: str) -> dict[str, FileType | None]:
        self.calls["read_directory"] += 1
        entries = super().read_directory(path)
        if self.shown is None:
            return entries
        return {name: kind for name, kind in entries.items() if posixpath.join(path, name) in self.shown}

    def read_link(self, path: str) -> str:
        self.calls["read_link"] += 1
        if not self._shows(path):
            raise FileNotFoundError(path)
        return super().read_link(path)

    def read_file(self, path: str) -> bytes:
        self.calls["read_file"] += 1
        if not self._shows(path):
            raise FileNotFoundError(path)
        return super().read_file(path)

    def read_files(self, paths: list[str]) -> list[bytes]:
        self.calls["read_files"] += 1
        for path in paths:
            if not self._shows(path):
                raise FileNotFoundError(path)
        return [SourceAccessor.read_file(self, path) for path in paths]


@dataclass(frozen=True, slots=True)
class Options:
    server: str
    port: int
    user: str
    provision: bool
    key: pathlib.Path
    python: str
    root: pathlib.Path
    files: pathlib.Path | None
    git: bool
    edit: pathlib.Path | None
    edit_comment: bool
    send: bool
    fetch_from: str | None
    rev: str | None
    store: str
    expr: str
    escape: str | None
    settings: dict[str, str]
    repeat: int
    load_config: bool
    trace: bool
    reads: pathlib.Path | None
    contents: pathlib.Path | None
    shapes: pathlib.Path | None


@dataclass(slots=True)
class Pass:
    seconds: float
    calls: dict[str, int]


@dataclass(slots=True)
class Report:
    mounted_at: str = ""
    # With `--fetch-from`: the form `show` picked for the input.
    form: str = ""
    shown_files: int | None = None
    value: Any = None  # Any: the project's own JSON, passed through.
    escape_error: str = ""
    hidden_asked: list[str] = field(default_factory=list)
    calls_mount: dict[str, int] = field(default_factory=dict)
    passes: list[Pass] = field(default_factory=list)
    # With `--edit`: the evaluation after the edit, on a new mount.
    edited: Pass | None = None
    edited_value: Any = None  # Any: the project's own JSON, passed through.
    # With `--send`: what the client sent at each mount.
    sent: show.Sent | None = None
    edited_sent: show.Sent | None = None
    # With `--git`: the bytes of the shape's chunks the client sent at
    # each mount.
    shape_sent: int | None = None
    edited_shape_sent: int | None = None
    seconds: dict[str, float] = field(default_factory=dict)
    # With `--trace`: each call of the first pass, in order.
    trace: list[tuple[str, str, int]] = field(default_factory=list)
    # With `--reads`: the paths the record holds after this run.
    recorded: int | None = None
    # With `--shapes`: whether each describe found the shape kept.
    kept: dict[str, bool] = field(default_factory=dict)


def shown_by(files: pathlib.Path | None) -> frozenset[str] | None:
    if files is None:
        return None
    return visible(line for line in files.read_text().splitlines() if line)


async def evaluate(state: AsyncEvalState, tree: Tracked | Counted | None, expr: str, base: str) -> tuple[Pass, Any]:
    """`tree` is None for a tree the server fetched: nothing to call back."""
    if tree is not None:
        tree.calls.clear()
    # The files a show sent were read through the tree too.
    if isinstance(tree, Counted):
        tree.trace.clear()
    started = time.monotonic()
    value = json.loads(await (await state.eval_expr(expr, base)).to_json())
    return Pass(time.monotonic() - started, {} if tree is None else dict(tree.calls)), value


def work_tree_at(root: pathlib.Path) -> Input:
    return input_from_attrs({"type": "git", "url": f"file://{root}"})


async def described(
    here: AsyncEvalState, root: pathlib.Path, shapes: FileContents | None, report: Report, step: str
) -> show.Tree:
    """The work tree at `root`, fetched and described in this process."""
    started = time.monotonic()
    tree = await show.fetched(here, work_tree_at(root), shapes)
    report.seconds[step] = time.monotonic() - started
    report.kept[step] = tree.shape.kept()
    return tree


async def run(options: Options) -> Report:
    report = Report()
    shown = shown_by(options.files)
    report.shown_files = None if shown is None else len(shown)
    server = ServerOptions(callbacks=True, load_config=options.load_config, contents=options.contents)
    async with AsyncSession(DUMMY) as local:
        here = local.eval(local.store())
        tree: Tracked | Counted | None = None
        work_tree: show.Tree | None = None
        local_path: StorePath | None = None
        remote_input: Input | None = None
        reads = None if options.reads is None else show.Reads.of(work_tree_at(options.root), options.reads)
        shapes = None if options.shapes is None else show.shapes_at(options.shapes)
        if options.fetch_from is not None:
            pinned = {} if options.rev is None else {"rev": options.rev}
            remote_input = input_from_attrs({"type": "git", "url": options.fetch_from, **pinned})
        elif options.git:
            # The client's own nix.conf turns on the feature `fetchTree` needs.
            load_config()
            fetched = await described(here, options.root, shapes, report, "describe")
            tree = Counted(fetched.accessor)
            work_tree = dataclasses.replace(fetched, accessor=tree)
        else:
            started = time.monotonic()
            local_path = Store(DUMMY).add_accessor_to_store("source", Tracked(options.root, shown))
            report.seconds["hash_locally"] = time.monotonic() - started
            tree = Tracked(options.root, shown)
        started = time.monotonic()
        async with (
            asyncssh.connect(
                options.server, options.port, username=options.user, client_keys=[str(options.key)], known_hosts=None
            ) as connection,
            (
                ssh.provisioned(connection, server, python=options.python)
                if options.provision
                else ssh.spawned(connection, ssh.server_command(server, python=options.python))
            ) as dial,
            remote.connect(dial, experimental_callbacks=True) as client,
        ):
            store = await client.acquire(AsyncStore, options.store)
            state = await client.acquire(AsyncEvalState, store, options.settings)
            report.seconds["connect"] = time.monotonic() - started

            started = time.monotonic()
            if remote_input is not None:
                fetched_there = await show.mounted(state, remote_input)
                report.form = show.form_for(state, remote_input)
                at = fetched_there.path
            elif work_tree is not None:
                recorded = None if reads is None else await reads.load()
                shown_tree = await show.show(state, work_tree, send=options.send, reads=recorded)
                at = shown_tree.path
                report.sent = shown_tree.sent
                report.shape_sent = shown_tree.shape
            else:
                at = await (await state.mount(tree, "source", local_path)).path()
            report.seconds["mount"] = time.monotonic() - started
            report.calls_mount = {} if tree is None else dict(tree.calls)
            report.mounted_at = await store.print_store_path(at)

            # Each pass a fresh EvalState over the same mount would be cold
            # again; the same state shows what its caches save.
            for _ in range(options.repeat):
                done, report.value = await evaluate(state, tree, options.expr, report.mounted_at)
                report.passes.append(done)
                if options.trace and isinstance(tree, Counted) and not report.trace:
                    report.trace = list(tree.trace)
            if reads is not None and work_tree is not None:
                report.recorded = len(await show.remember(reads, work_tree, shown_tree))

            if work_tree is not None and options.edit is not None:
                edited_file = anyio.Path(options.root / options.edit)
                if options.edit_comment:
                    # A Nix file the evaluation reads stays valid, and changes.
                    await edited_file.write_text(f"{await edited_file.read_text()}# edited {time.time_ns()}\n")
                else:
                    await edited_file.write_text(f"edited {time.time_ns()}\n")
                fetched = await described(here, options.root, shapes, report, "describe_edited")
                edited = Counted(fetched.accessor)
                started = time.monotonic()
                again = await show.show(state, dataclasses.replace(fetched, accessor=edited), send=options.send)
                report.edited_sent = again.sent
                report.edited_shape_sent = again.shape
                report.seconds["mount_edited"] = time.monotonic() - started
                report.edited, report.edited_value = await evaluate(
                    state, edited, options.expr, await store.print_store_path(again.path)
                )

            if options.escape is not None:
                try:
                    await state.eval_expr(options.escape)
                except Exception as error:  # noqa: BLE001 -- the error text is the result
                    report.escape_error = str(error)
            report.hidden_asked = [] if tree is None else sorted(tree.hidden_asked)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", required=True)
    parser.add_argument("--port", type=int, default=22)
    parser.add_argument("--key", type=pathlib.Path, required=True)
    parser.add_argument("--python", required=True, help="the interpreter on the server")
    parser.add_argument("--root", type=pathlib.Path, required=True)
    parser.add_argument("--files", type=pathlib.Path, help="the files to show, one relative path a line")
    parser.add_argument("--git", action="store_true", help="ROOT is a git work tree, shown as Nix fetches it")
    parser.add_argument("--edit", type=pathlib.Path, help="with --git: edit this file, show the tree again")
    parser.add_argument(
        "--edit-comment", action="store_true", help="with --edit: append a Nix comment to the file, not replace it"
    )
    parser.add_argument("--send", action="store_true", help="with --git: send the files the server lacks")
    parser.add_argument("--fetch-from", help="a git URL the server fetches itself, in place of ROOT")
    parser.add_argument("--rev", help="with --fetch-from: the commit")
    parser.add_argument("--store", default="daemon", help="the store URI the server opens")
    parser.add_argument("--expr", default="import ./default.nix", help="evaluated in the mounted tree")
    parser.add_argument("--escape", help="an expression that must fail on the server")
    parser.add_argument("--setting", nargs=2, action="append", default=[], metavar=("NAME", "VALUE"))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--load-config", action="store_true", help="the server reads its own nix.conf")
    parser.add_argument("--user", default="root")
    parser.add_argument("--provision", action="store_true", help="copy the closure to a server that lacks it")
    parser.add_argument("--trace", action="store_true", help="with --git: report each call of the first pass")
    parser.add_argument(
        "--reads", type=pathlib.Path, help="with --git: send the files this record names, then add this run's reads"
    )
    parser.add_argument(
        "--contents", type=pathlib.Path, help="the server keeps the file contents its states read in this directory"
    )
    parser.add_argument(
        "--shapes", type=pathlib.Path, help="with --git: keep each work tree's shape here, by its fingerprint"
    )
    args = parser.parse_args()
    options = Options(
        server=args.server,
        port=args.port,
        user=args.user,
        provision=args.provision,
        key=args.key,
        python=args.python,
        root=args.root,
        files=args.files,
        git=args.git,
        edit=args.edit,
        edit_comment=args.edit_comment,
        send=args.send,
        fetch_from=args.fetch_from,
        rev=args.rev,
        store=args.store,
        expr=args.expr,
        escape=args.escape,
        settings=dict(args.setting),
        repeat=args.repeat,
        load_config=args.load_config,
        trace=args.trace,
        reads=args.reads,
        contents=args.contents,
        shapes=args.shapes,
    )
    json.dump(asdict(anyio.run(run, options)), sys.stdout)


if __name__ == "__main__":
    main()
