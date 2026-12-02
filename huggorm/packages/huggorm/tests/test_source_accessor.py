"""File trees Python serves to Nix (nixidae/nixidae#737).

A `SourceAccessor` subclass answers four hooks, and Nix reads the tree
through them: `add_accessor_to_store` dumps it as a NAR, and
`EvalState.mount` shows it to the evaluator at its store path.
"""

import hashlib
import itertools
import json
import os
import pathlib
import threading
from typing import Any

import pytest

from huggorm_bindings import FileType, Hash, HashAlgorithm, SourceAccessor, Stat, Store
from huggorm_bindings.errors import NixError
from huggorm_dsl.declare import DETERMINATE

TREE: dict[str, Any] = {
    "/hello.txt": b"hello\n",
    "/bin/run": (b"#!/bin/sh\necho run\n", True),
    "/link": "hello.txt",
    "/empty": {},
}
_names = itertools.count()


def dummy() -> Any:
    return Store("dummy://?read-only=false")


def _dirs(tree: dict[str, Any]) -> frozenset[str]:
    """Each directory of *tree*: the root, every empty one, every parent."""
    dirs = {"/"}
    for path, node in tree.items():
        if isinstance(node, dict):
            dirs.add(path)
        parent = os.path.dirname(path)
        while parent not in dirs:
            dirs.add(parent)
            parent = os.path.dirname(parent)
    return frozenset(dirs)


class Memory(SourceAccessor):
    """A tree in a dict: bytes, (bytes, executable), a symlink target as
    a str, or a dict for an empty directory."""

    def __init__(self, tree: dict[str, Any]) -> None:
        super().__init__()
        self.tree = tree
        # Once, not per hook call: a walk lstats every path, and a pass
        # over the tree for each made 4,000 files take 354 s under ASan
        # (nixidae/nixidae#1751). No test changes a tree it has handed over.
        self.dirs = _dirs(tree)

    def maybe_lstat(self, path: str) -> Stat | None:
        if path in self.dirs:
            return Stat(FileType.DIRECTORY)
        node = self.tree.get(path)
        if node is None:
            return None
        if isinstance(node, str):
            return Stat(FileType.SYMLINK)
        data, executable = node if isinstance(node, tuple) else (node, False)
        return Stat(FileType.REGULAR, len(data), executable)

    def read_directory(self, path: str) -> dict[str, FileType | None]:
        prefix = path.rstrip("/") + "/"
        names = {
            p[len(prefix) :].split("/")[0] for p in [*self.tree, *self.dirs] if p.startswith(prefix) and p != prefix
        }
        entries: dict[str, FileType | None] = {}
        for name in sorted(names):
            stat = self.maybe_lstat(prefix + name)
            assert stat is not None
            entries[name] = stat.type()
        return entries

    def read_link(self, path: str) -> str:
        node = self.tree[path]
        assert isinstance(node, str)
        return node

    def read_file(self, path: str) -> bytes:
        node = self.tree[path]
        data: bytes = node[0] if isinstance(node, tuple) else node
        return data


def on_disk(root: pathlib.Path, tree: dict[str, Any]) -> pathlib.Path:
    for path, node in tree.items():
        at = root / path.lstrip("/")
        at.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(node, dict):
            at.mkdir()
        elif isinstance(node, str):
            at.symlink_to(node)
        else:
            data, executable = node if isinstance(node, tuple) else (node, False)
            at.write_bytes(data)
            at.chmod(0o755 if executable else 0o644)
    return root


def test_nix_reads_a_python_tree_as_it_reads_the_same_tree_on_disk(tmp_path: pathlib.Path) -> None:
    store = dummy()
    from_python = store.add_accessor_to_store("tree", Memory(TREE))
    from_disk = store.add_path_to_store("tree", str(on_disk(tmp_path / "t", TREE)))
    assert from_python == from_disk


def test_a_path_inside_the_tree(tmp_path: pathlib.Path) -> None:
    store = dummy()
    from_python = store.add_accessor_to_store("run", Memory(TREE), "/bin")
    from_disk = store.add_path_to_store("run", str(on_disk(tmp_path / "t", TREE) / "bin"))
    assert from_python == from_disk


def test_python_reads_the_hooks() -> None:
    memory = Memory(TREE)
    stat = memory.maybe_lstat("/bin/run")
    assert stat is not None
    assert (stat.type(), stat.file_size(), stat.is_executable()) == (FileType.REGULAR, 19, True)
    assert memory.maybe_lstat("/absent") is None
    assert memory.read_directory("/") == {
        "bin": FileType.DIRECTORY,
        "empty": FileType.DIRECTORY,
        "hello.txt": FileType.REGULAR,
        "link": FileType.SYMLINK,
    }


def test_an_entry_with_no_type_is_read_as_one_to_lstat() -> None:
    class NamesOnly(Memory):
        def read_directory(self, path: str) -> dict[str, FileType | None]:
            return dict.fromkeys(super().read_directory(path))

    store = dummy()
    assert store.add_accessor_to_store("tree", NamesOnly(TREE)) == (store.add_accessor_to_store("tree", Memory(TREE)))


def test_a_layer_overrides_one_file_and_forwards_the_rest(tmp_path: pathlib.Path) -> None:
    """A virtual file over a tree: the layer answers `/hello.txt`, and
    `super()` reaches the tree below for everything else."""

    class Greeting(SourceAccessor):
        def maybe_lstat(self, path: str) -> Stat | None:
            if path == "/hello.txt":
                return Stat(FileType.REGULAR, 3)
            return super().maybe_lstat(path)

        def read_file(self, path: str) -> bytes:
            if path == "/hello.txt":
                return b"hi\n"
            return super().read_file(path)

    store = dummy()
    layered = store.add_accessor_to_store("tree", Greeting(Memory(TREE)))
    changed = {**TREE, "/hello.txt": b"hi\n"}
    assert layered == store.add_path_to_store("tree", str(on_disk(tmp_path / "t", changed)))


def test_a_raising_hook_is_an_error() -> None:
    class Broken(Memory):
        def read_file(self, path: str) -> bytes:
            raise RuntimeError(f"cannot read {path}")

    with pytest.raises(RuntimeError, match="cannot read /bin/run"):
        dummy().add_accessor_to_store("tree", Broken(TREE))


def test_an_accessor_with_nothing_below_raises() -> None:
    with pytest.raises(Exception, match="nothing below it"):
        SourceAccessor().read_file("/")


SOURCE: dict[str, Any] = {
    "/default.nix": b"""{
  imported = import ./sub/x.nix;
  joined = builtins.readFile (./. + "/hello.txt");
  listed = builtins.readDir ./.;
  missing = builtins.pathExists ./absent;
  linked = builtins.readFile ./link;
}
""",
    "/sub/x.nix": b"41 + 1\n",
    "/hello.txt": b"hello\n",
    "/link": "hello.txt",
}


@pytest.mark.parametrize("pure", [False, True])
def test_the_evaluator_reads_a_mounted_tree(pure: bool) -> None:
    """Path arithmetic and pure evaluation both reach the mount
    (nixidae/nixidae#738)."""
    from huggorm_bindings import EvalState

    store = dummy()
    state = EvalState(store, {"pure-eval": str(pure).lower()})
    path = state.mount(Memory(SOURCE)).path()
    assert path == dummy().add_accessor_to_store("source", Memory(SOURCE))
    entry = f"{store.print_store_path(path)}/default.nix"
    got = json.loads(state.eval_file(entry).to_json())
    assert got == {
        "imported": 42,
        "joined": "hello\n",
        "listed": {"default.nix": "regular", "hello.txt": "regular", "link": "symlink", "sub": "directory"},
        "missing": False,
        "linked": "hello\n",
    }


def test_mounting_reads_without_adding() -> None:
    from huggorm_bindings import EvalState

    store = dummy()
    path = EvalState(store).mount(Memory(SOURCE)).path()
    assert not store.is_valid_path(path)


def test_interpolating_a_mounted_path_copies_it_through_python() -> None:
    from huggorm_bindings import EvalState

    store = dummy()
    state = EvalState(store)
    path = state.mount(Memory(SOURCE)).path()
    sub = f"{store.print_store_path(path)}/sub"
    copied = state.eval_expr(f'"${{{sub}}}"').string_value()
    added = store.add_accessor_to_store("sub", Memory(SOURCE), "/sub")
    assert copied == store.print_store_path(added)


def opened(cls: type, underlying: Any = None) -> Any:
    """A `LayeredStore` subclass over `underlying`, through a fresh scheme."""
    from huggorm_bindings import LayeredStoreConfig, register_store_implementation

    name = f"accessor-test-{next(_names)}"

    def factory(config: LayeredStoreConfig) -> Any:
        return cls(config, underlying)

    register_store_implementation(name, [name], factory)
    return Store(f"{name}://")


def test_python_reads_a_store_object() -> None:
    store = dummy()
    held = store.add_accessor_to_store("tree", Memory(TREE))
    tree = store.get_fs_accessor(held)
    assert tree is not None
    assert tree.read_file("/hello.txt") == b"hello\n"
    stat = tree.maybe_lstat("/bin/run")
    assert stat is not None and stat.is_executable()
    assert tree.read_link("/link") == "hello.txt"
    assert tree.read_directory("/") == {
        "bin": "directory",
        "empty": "directory",
        "hello.txt": "regular",
        "link": "symlink",
    }
    assert tree.maybe_lstat("/absent") is None
    absent = store.parse_store_path("/nix/store/00000000000000000000000000000000-absent")
    assert store.get_fs_accessor(absent) is None


def test_a_layer_over_a_store_object() -> None:
    """A virtual file over a real store object: Python reads the object
    through Nix, and Nix reads the layer through Python."""

    class Greeting(SourceAccessor):
        def read_file(self, path: str) -> bytes:
            if path == "/hello.txt":
                return b"hi\n"
            return super().read_file(path)

        def maybe_lstat(self, path: str) -> Stat | None:
            if path == "/hello.txt":
                return Stat(FileType.REGULAR, 3)
            return super().maybe_lstat(path)

    store = dummy()
    held = store.add_accessor_to_store("tree", Memory(TREE))
    layered = store.add_accessor_to_store("tree", Greeting(store.get_fs_accessor(held)))
    assert layered == store.add_accessor_to_store("tree", Memory({**TREE, "/hello.txt": b"hi\n"}))


def test_a_python_store_falls_through_to_the_store_below() -> None:
    from huggorm_bindings import LayeredStore

    below = dummy()
    held = below.add_accessor_to_store("tree", Memory(TREE))
    tree = Store.get_fs_accessor(opened(LayeredStore, below), held)
    assert tree is not None and tree.read_file("/hello.txt") == b"hello\n"


def test_the_evaluator_reads_a_python_store() -> None:
    """A store path no store holds: the Python store answers its files,
    and the evaluator reads them through the store's whole-store
    accessor."""
    from huggorm_bindings import EvalState, LayeredStore

    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    asked: list[bool] = []

    class Virtual(LayeredStore):
        def get_fs_accessor(self, wanted: Any, require_valid_path: bool = True) -> SourceAccessor | None:
            asked.append(require_valid_path)
            return Memory(SOURCE) if wanted == path else None

    store = opened(Virtual, dummy())
    state = EvalState(store)
    entry = f"{store.print_store_path(path)}/default.nix"
    assert json.loads(state.eval_file(entry).to_json())["imported"] == 42
    assert asked == [False]


def test_mounting_at_a_given_path_reads_nothing_until_evaluation() -> None:
    """A remote client hashes its own tree and sends the path, so the
    server does not read every file over the connection to hash it."""
    from huggorm_bindings import EvalState

    reads: list[str] = []

    class Counted(Memory):
        def maybe_lstat(self, path: str) -> Stat | None:
            reads.append(path)
            return super().maybe_lstat(path)

    store = dummy()
    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    state = EvalState(store)
    mounted = state.mount(Counted(SOURCE), path=path)
    assert mounted.path() == path and mounted.is_mounted()
    assert reads == []
    entry = f"{store.print_store_path(path)}/default.nix"
    assert json.loads(state.eval_file(entry).to_json())["imported"] == 42
    assert reads


def test_a_given_path_the_store_holds_keeps_the_store_content() -> None:
    """A caller cannot mount other files over a real store object."""
    from huggorm_bindings import EvalState

    store = dummy()
    path = store.add_accessor_to_store("source", Memory(SOURCE))
    state = EvalState(store)
    assert not state.mount(Memory({**SOURCE, "/sub/x.nix": b"0\n"}), path=path).is_mounted()
    entry = f"{store.print_store_path(path)}/default.nix"
    assert json.loads(state.eval_file(entry).to_json())["imported"] == 42


def test_mounting_again_rebinds_the_mount() -> None:
    """Nix keeps the first accessor at a mount point, so huggorm swaps
    the tree behind its own mount. The second accessor answers the reads
    the first one never made."""
    from huggorm_bindings import EvalState

    first: list[str] = []
    second: list[str] = []

    class Logged(Memory):
        def __init__(self, tree: dict[str, Any], log: list[str]) -> None:
            super().__init__(tree)
            self.log = log

        def read_file(self, path: str) -> bytes:
            self.log.append(path)
            return super().read_file(path)

    # A given path, so neither mount hashes the tree through its accessor.
    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    store = dummy()
    state = EvalState(store)
    mounted = state.mount(Logged(SOURCE, first), path=path)
    root = store.print_store_path(path)
    assert state.eval_file(f"{root}/sub/x.nix").integer() == 42
    again = state.mount(Logged(SOURCE, second), path=path)
    assert again.path() == mounted.path() == path
    assert json.loads(state.eval_file(f"{root}/default.nix").to_json())["joined"] == "hello\n"
    assert first == ["/sub/x.nix"]
    assert "/default.nix" in second and "/sub/x.nix" not in second


def test_rebind_swaps_the_tree_and_mount_at_finds_it() -> None:
    from huggorm_bindings import EvalState
    from huggorm_bindings.errors import NixError

    store = dummy()
    state = EvalState(store)
    mounted = state.mount(Memory(SOURCE))
    path = mounted.path()
    found = state.mount_at(path)
    assert found.path() == path
    # The same tree, as the contract asks: only the accessor changes.
    rebound = Calls(SOURCE)
    found.rebind(rebound)
    entry = f"{store.print_store_path(path)}/hello.txt"
    assert state.eval_expr(f"builtins.readFile {entry}").string_value() == "hello\n"
    assert "read /hello.txt" in rebound.calls
    with pytest.raises(NixError, match="nothing huggorm mounted"):
        state.mount_at(dummy().add_accessor_to_store("other", Memory(SOURCE)))


class Calls(Memory):
    """`Memory`, with each hook call recorded as `<hook> <path>`."""

    def __init__(self, tree: dict[str, Any]) -> None:
        super().__init__(tree)
        self.calls: list[str] = []

    def maybe_lstat(self, path: str) -> Stat | None:
        self.calls.append(f"lstat {path}")
        return super().maybe_lstat(path)

    def read_directory(self, path: str) -> dict[str, FileType | None]:
        self.calls.append(f"readdir {path}")
        return super().read_directory(path)

    def read_link(self, path: str) -> str:
        self.calls.append(f"readlink {path}")
        return super().read_link(path)

    def read_file(self, path: str) -> bytes:
        self.calls.append(f"read {path}")
        return super().read_file(path)


def test_a_mount_answers_a_read_it_made_once() -> None:
    """The store path names the content, so the mount keeps every answer.
    A pass that runs its reads again costs the accessor nothing: each
    would be one round trip to a remote client."""
    from huggorm_bindings import EvalState

    tree = Calls(SOURCE)
    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    store = dummy()
    state = EvalState(store)
    state.mount(tree, path=path)
    root = store.print_store_path(path)
    rerun = (
        f"[ (builtins.readDir {root}/sub) (builtins.readFile {root}/hello.txt) (builtins.pathExists {root}/absent) ]"
    )
    state.eval_expr(rerun).to_json()
    assert any(c.startswith("read ") for c in tree.calls) and any(c.startswith("readdir ") for c in tree.calls)
    tree.calls.clear()
    state.eval_expr(rerun).to_json()
    assert tree.calls == []


def test_a_shape_leaves_only_file_contents_to_read() -> None:
    """With the tree's shape, the mount answers every stat, listing and
    link itself, and a path the shape lacks does not exist."""
    from huggorm_bindings import EvalState

    tree = Calls(SOURCE)
    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    store = dummy()
    state = EvalState(store)
    shaped(state, tree, SOURCE, path)
    entry = f"{store.print_store_path(path)}/default.nix"
    got = json.loads(state.eval_file(entry).to_json())
    assert got["missing"] is False and got["linked"] == "hello\n"
    assert got["listed"] == {"default.nix": "regular", "hello.txt": "regular", "link": "symlink", "sub": "directory"}
    assert tree.calls and all(c.startswith("read ") for c in tree.calls), tree.calls


def test_a_filesystem_tree_reads_as_nix_reads_it(tmp_path: pathlib.Path) -> None:
    from huggorm_bindings import filesystem_accessor

    root = on_disk(tmp_path / "t", TREE)
    store = dummy()
    assert store.add_accessor_to_store("tree", filesystem_accessor(root)) == store.add_path_to_store("tree", str(root))


def test_a_filesystem_tree_stays_inside_its_root(tmp_path: pathlib.Path) -> None:
    """A symlink is not followed, and `..` does not leave the root."""
    from huggorm_bindings import filesystem_accessor

    (tmp_path / "outside").write_bytes(b"secret")
    root = on_disk(tmp_path / "t", {**TREE, "/out": "../outside"})
    tree = filesystem_accessor(root)
    out = tree.maybe_lstat("/out")
    assert out is not None and out.type() == FileType.SYMLINK
    assert tree.read_link("/out") == "../outside"
    assert tree.maybe_lstat("/../outside") is None
    assert tree.read_file("/hello.txt") == b"hello\n"


def hashes_of(tree: dict[str, Any]) -> dict[str, str]:
    """Each regular file's SHA-256, in hex, as a client sends it."""
    files = {path: node for path, node in tree.items() if isinstance(node, (bytes, tuple))}
    return {
        path: hashlib.sha256(node[0] if isinstance(node, tuple) else node).hexdigest() for path, node in files.items()
    }


def shaped(state: Any, accessor: SourceAccessor, content: dict[str, Any], path: Any) -> Any:
    """Mount `accessor` at `path` with the shape of `content`, and send
    the chunks the state lacks, as a client does."""
    shape = state.tree_shape(Memory(content))
    mounted = state.mount(accessor, path=path, shape=shape.chunk_hashes())
    if mounted.shape_lacking():
        assert mounted.supply_shape(shape.chunks())
    return mounted


def test_after_an_edit_only_the_changed_file_is_read() -> None:
    """An edit moves the tree to a new store path, so a new mount. With
    each file's hash, the state answers the unchanged files with the
    bytes the last mount read."""
    from huggorm_bindings import EvalState

    edited_tree = {**SOURCE, "/hello.txt": b"edited\n"}
    store = dummy()
    state = EvalState(store)
    before, after = Calls(SOURCE), Calls(edited_tree)
    for tree, content in ((before, SOURCE), (after, edited_tree)):
        path = dummy().add_accessor_to_store("source", Memory(content))
        shaped(state, tree, content, path)
        got = json.loads(state.eval_file(f"{store.print_store_path(path)}/default.nix").to_json())
    assert got["joined"] == "edited\n"
    assert "read /default.nix" in before.calls
    assert after.calls == ["read /hello.txt"]


def test_a_mount_names_every_file_it_read_held_or_not() -> None:
    """After an edit the state holds every file but the edited one, so
    the tree is asked for one file. The mount still names each file the
    evaluator read: the next show needs them all."""
    from huggorm_bindings import EvalState

    edited_tree = {**SOURCE, "/hello.txt": b"edited\n"}
    store = dummy()
    state = EvalState(store)
    before, after = Calls(SOURCE), Calls(edited_tree)
    mounts = []
    for tree, content in ((before, SOURCE), (after, edited_tree)):
        path = dummy().add_accessor_to_store("source", Memory(content))
        mounted = shaped(state, tree, content, path)
        assert mounted.read_paths() == []
        state.eval_file(f"{store.print_store_path(path)}/default.nix").to_json()
        mounts.append(mounted)
    assert after.calls == ["read /hello.txt"]
    read = {c.removeprefix("read ") for c in before.calls if c.startswith("read ")}
    assert set(mounts[0].read_paths()) == set(mounts[1].read_paths()) == read
    assert "/hello.txt" in read and "/default.nix" in read


def _read_by(contents: Any, store: Any, tree: dict[str, Any], *, shape: bool = True) -> list[str]:
    """Evaluate `tree` in a new state over `contents`, and answer the
    files that state read from the tree itself. Without `shape`, the
    contents hold file bytes alone."""
    from huggorm_bindings import EvalState

    state = EvalState(store, None, None, contents)
    calls = Calls(tree)
    path = dummy().add_accessor_to_store("source", Memory(tree))
    if shape:
        shaped(state, calls, tree, path)
    else:
        state.mount(calls, path=path)
    state.eval_file(f"{store.print_store_path(path)}/default.nix").to_json()
    return sorted({c.removeprefix("read ") for c in calls.calls if c.startswith("read ")})


def test_a_second_state_over_the_same_file_contents_reads_nothing_back(tmp_path: pathlib.Path) -> None:
    """nixidae/nixidae#1710: contents on disk outlive the state that read
    them, the shape's chunks with them. A state over contents of its own
    reads every file again."""
    from huggorm_bindings import EvalState, FileContents

    store = dummy()
    kept = FileContents(tmp_path / "contents", 1 << 20)
    first = _read_by(kept, store, SOURCE)
    assert first == ["/default.nix", "/hello.txt", "/sub/x.nix"]
    assert _read_by(kept, store, SOURCE) == []
    assert _read_by(FileContents(tmp_path / "contents", 1 << 20), store, SOURCE) == []
    assert _read_by(None, store, SOURCE) == first
    on_disk = {p.name for p in (tmp_path / "contents").iterdir()}
    chunks = EvalState(store).tree_shape(Memory(SOURCE)).chunk_hashes()
    assert on_disk == {hashes_of(SOURCE)[p] for p in first} | set(chunks)
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in (tmp_path / "contents").iterdir())


def test_a_file_gone_or_altered_on_disk_is_read_from_the_tree(tmp_path: pathlib.Path) -> None:
    """Bytes read back are hashed again: altered bytes answer nothing and
    go. A file another server removed is read through the tree."""
    from huggorm_bindings import FileContents

    store = dummy()
    kept = FileContents(tmp_path / "contents", 1 << 20)
    _read_by(kept, store, SOURCE)
    (tmp_path / "contents" / hashes_of(SOURCE)["/sub/x.nix"]).write_bytes(b"1 + 1\n")
    (tmp_path / "contents" / hashes_of(SOURCE)["/hello.txt"]).unlink()
    assert _read_by(kept, store, SOURCE) == ["/hello.txt", "/sub/x.nix"]
    assert kept.holds(hashes_of(SOURCE)["/sub/x.nix"])
    assert (tmp_path / "contents" / hashes_of(SOURCE)["/sub/x.nix"]).read_bytes() == SOURCE["/sub/x.nix"]


def test_past_its_budget_the_least_recently_used_file_goes(tmp_path: pathlib.Path) -> None:
    """`/default.nix` is read first and is the largest. Keeping the
    third file passes the budget, so it goes, and the two small ones stay."""
    from huggorm_bindings import FileContents

    sizes = {p: len(SOURCE[p]) for p in ("/default.nix", "/sub/x.nix", "/hello.txt")}
    kept = FileContents(tmp_path / "contents", sum(sizes.values()) - 1)
    _read_by(kept, dummy(), SOURCE, shape=False)
    held = {p for p, h in hashes_of(SOURCE).items() if kept.holds(h)}
    assert held == {"/sub/x.nix", "/hello.txt"}
    assert {p.name for p in (tmp_path / "contents").iterdir()} == {hashes_of(SOURCE)[p] for p in held}


def test_contents_that_cannot_be_written_keep_nothing_and_fail_nothing(tmp_path: pathlib.Path) -> None:
    from huggorm_bindings import FileContents

    (tmp_path / "a-file").write_text("")
    kept = FileContents(tmp_path / "a-file" / "contents", 1 << 20)
    store = dummy()
    assert _read_by(kept, store, SOURCE) == ["/default.nix", "/hello.txt", "/sub/x.nix"]
    assert not any(kept.holds(h) for h in hashes_of(SOURCE).values())


def test_lacking_names_one_path_for_each_content_of_those_asked() -> None:
    """Two files with the same bytes are one content to send. A path the
    tree does not show is not lacking, and a held content is not."""
    from huggorm_bindings import EvalState

    tree = {"/a.txt": b"same\n", "/b.txt": b"same\n", "/c.txt": b"other\n", "/d.txt": b"third\n"}
    state = EvalState(dummy())
    path = dummy().add_accessor_to_store("source", Memory(tree))
    mounted = shaped(state, Memory(tree), tree, path)
    assert mounted.supply([b"third\n"]) == 1
    assert sorted(mounted.lacking()) in (["/a.txt", "/c.txt"], ["/b.txt", "/c.txt"])
    assert mounted.lacking_among(["/b.txt", "/a.txt", "/d.txt", "/gone.txt"]) == ["/b.txt"]
    assert mounted.lacking_among([]) == []


def test_bytes_that_are_not_the_shown_hashs_are_refused() -> None:
    """A file whose bytes are not the ones its hash names is refused: the
    tree changed after it was shown, as a work tree does when it is
    edited. The state keeps the bytes under the hash it computed, so a
    later mount that names that hash reads nothing."""
    from huggorm_bindings import EvalState

    store = dummy()
    state = EvalState(store)
    shown = hashlib.sha256(b"something else\n").hexdigest()
    salted = {**SOURCE, "/salt": b"1\n"}
    first, second = Calls(SOURCE), Calls(salted)

    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    shaped(state, first, {**SOURCE, "/hello.txt": b"something else\n"}, path)
    entry = f"{store.print_store_path(path)}/hello.txt"
    with pytest.raises(NixError, match=f"'/hello.txt' in '.*' changed after its tree was shown: its hash was {shown}"):
        state.eval_expr(f"builtins.readFile {entry}").string_value()
    assert first.calls == ["read /hello.txt"]

    path = dummy().add_accessor_to_store("source", Memory(salted))
    shaped(state, second, salted, path)
    entry = f"{store.print_store_path(path)}/hello.txt"
    assert state.eval_expr(f"builtins.readFile {entry}").string_value() == "hello\n"
    assert second.calls == []


def test_the_shape_of_a_tree_is_what_a_mount_takes() -> None:
    """`tree_shape` answers what a client computed by hand: the NAR hash
    that names the store path, each file's hash, and every path in
    chunks named by their hashes. A state that holds no chunk asks for
    each, and with them reads nothing to mount."""
    from huggorm_bindings import EvalState

    store = dummy()
    state = EvalState(store)
    shape = state.tree_shape(Memory(SOURCE))
    assert shape.hashes() == hashes_of(SOURCE)
    assert shape.chunk_hashes() == [hashlib.sha256(chunk).hexdigest() for chunk in shape.chunks()]
    entries = [entry for chunk in shape.chunks() for entry in json.loads(chunk)]
    assert entries == [
        ["/", "d"],
        ["/default.nix", "f", len(SOURCE["/default.nix"]), False, hashes_of(SOURCE)["/default.nix"]],
        ["/hello.txt", "f", 6, False, hashes_of(SOURCE)["/hello.txt"]],
        ["/link", "l", "hello.txt"],
        ["/sub", "d"],
        ["/sub/x.nix", "f", 7, False, hashes_of(SOURCE)["/sub/x.nix"]],
    ]
    tree = Calls(SOURCE)
    mounted = state.mount(tree, nar_hash=shape.nar_hash(), shape=shape.chunk_hashes())
    assert mounted.shape_lacking() == list(dict.fromkeys(shape.chunk_hashes()))
    assert mounted.supply_shape(shape.chunks())
    assert mounted.shape_lacking() == []
    assert mounted.path() == dummy().add_accessor_to_store("source", Memory(SOURCE))
    assert tree.calls == []


def _many(edit: dict[str, Any] | None = None) -> dict[str, Any]:
    """A tree of 4,000 files in 37 directories: several chunks."""
    return {**{f"/d{i % 37}/f{i}.nix": f"{i}\n".encode() for i in range(4000)}, **(edit or {})}


def test_an_edit_changes_the_one_chunk_that_holds_it() -> None:
    """A cut follows a path, not a count, so an edited, added or removed
    file changes the chunk that holds it and no other."""
    from huggorm_bindings import EvalState

    state = EvalState(dummy())
    before = state.tree_shape(Memory(_many())).chunk_hashes()
    assert len(before) > 3
    edited = state.tree_shape(Memory(_many({"/d5/f5.nix": b"edited\n"}))).chunk_hashes()
    added = state.tree_shape(Memory(_many({"/d5/new.nix": b"new\n"}))).chunk_hashes()
    removed = _many()
    del removed["/d5/f5.nix"]
    for after in (edited, added, state.tree_shape(Memory(removed)).chunk_hashes()):
        assert len(set(after) - set(before)) == 1
        assert len(set(before) - set(after)) == 1


def test_a_state_over_the_same_contents_holds_the_shape(tmp_path: pathlib.Path) -> None:
    """The chunks a mount took outlive its state, as file bytes do, so
    the next state of the principal is sent none."""
    from huggorm_bindings import EvalState, FileContents

    kept = FileContents(tmp_path / "contents", 1 << 20)
    shape = EvalState(dummy()).tree_shape(Memory(SOURCE))
    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    first = EvalState(dummy(), None, None, kept).mount(Memory(SOURCE), path=path, shape=shape.chunk_hashes())
    assert first.shape_lacking() == shape.chunk_hashes()
    assert first.supply_shape(shape.chunks())
    store = dummy()
    tree = Calls(SOURCE)
    state = EvalState(store, None, None, kept)
    again = state.mount(tree, path=path, shape=shape.chunk_hashes())
    assert again.shape_lacking() == []
    state.eval_file(f"{store.print_store_path(path)}/default.nix").to_json()
    assert tree.calls and all(c.startswith("read ") for c in tree.calls), tree.calls
    alone = EvalState(dummy()).mount(Memory(SOURCE), path=path, shape=shape.chunk_hashes())
    assert alone.shape_lacking() == shape.chunk_hashes()


def test_until_the_whole_shape_is_in_the_tree_answers() -> None:
    """A mount that lacks a chunk knows nothing of the shape: the tree
    answers stats and listings, and no file is lacking yet."""
    from huggorm_bindings import EvalState

    store = dummy()
    state = EvalState(store)
    shape = state.tree_shape(Memory(_many()))
    tree = Calls(_many())
    path = dummy().add_accessor_to_store("source", Memory(_many()))
    mounted = state.mount(tree, path=path, shape=shape.chunk_hashes())
    assert not mounted.supply_shape(shape.chunks()[:-1])
    assert mounted.lacking() == []
    assert state.eval_expr(f"builtins.pathExists {store.print_store_path(path)}/d5/f5.nix").boolean()
    assert tree.calls
    assert mounted.supply_shape(shape.chunks()[-1:])
    assert len(mounted.lacking()) == 4000


def test_a_shape_reads_each_file_once() -> None:
    """nixidae/nixidae#1708: a tree whose NAR hash is not cached is hashed
    file by file as its NAR is, not read a second time."""
    from huggorm_bindings import EvalState

    tree = Calls(SOURCE)
    shape = EvalState(dummy()).tree_shape(tree)
    reads = [c for c in tree.calls if c.startswith("read ")]
    assert sorted(reads) == sorted(f"read {p}" for p in hashes_of(SOURCE))
    assert shape.hashes() == hashes_of(SOURCE)


def test_a_tree_without_a_fingerprint_is_described_each_time(tmp_path: pathlib.Path) -> None:
    """A Python subclass may change what it shows, so it has no
    fingerprint, and a kept shape would name a tree it no longer is."""
    from huggorm_bindings import EvalState, FileContents

    shapes = FileContents(tmp_path / "shapes", 1 << 20)
    state = EvalState(dummy())
    for _ in range(2):
        tree = Calls(SOURCE)
        assert not state.tree_shape(tree, shapes).kept()
        assert tree.calls


def test_an_evicted_chunk_is_asked_for_again(tmp_path: pathlib.Path) -> None:
    """A chunk another process removed, or the budget evicted, is not
    held: the mount names it, and the show sends it again."""
    from huggorm_bindings import EvalState, FileContents

    kept = FileContents(tmp_path / "contents", 1 << 20)
    shape = EvalState(dummy()).tree_shape(Memory(_many()))
    path = dummy().add_accessor_to_store("source", Memory(_many()))
    first = EvalState(dummy(), None, None, kept).mount(Memory(_many()), path=path, shape=shape.chunk_hashes())
    assert first.supply_shape(shape.chunks())
    gone = shape.chunk_hashes()[1]
    (tmp_path / "contents" / gone).unlink()
    store = dummy()
    tree = Calls(_many())
    state = EvalState(store, None, None, kept)
    again = state.mount(tree, path=path, shape=shape.chunk_hashes())
    assert again.shape_lacking() == [gone]
    assert again.supply_shape([shape.chunks()[1]])
    root = store.print_store_path(path)
    assert state.eval_expr(f"builtins.readFile {root}/d5/f5.nix").string_value() == "5\n"
    assert all(c.startswith("read ") for c in tree.calls), tree.calls


class Overlapping(Calls):
    """`Calls`, whose read of `/hello.txt` waits for a second one to
    start, for up to two seconds: two reads at once both get here."""

    def __init__(self, tree: dict[str, Any]) -> None:
        super().__init__(tree)
        self.entered = 0
        self.second = threading.Event()

    def read_file(self, path: str) -> bytes:
        if path == "/hello.txt":
            self.entered += 1
            if self.entered == 2:
                self.second.set()
            self.second.wait(timeout=2)
        return super().read_file(path)


@pytest.mark.skipif(not DETERMINATE, reason="parallel evaluation is Determinate Nix's")
def test_threads_that_miss_one_file_at_once_read_it_once(parallel_state: Any) -> None:
    """nixidae/nixidae#1721: evaluator threads that miss the same file
    while one reads it wait for that read; the tree is asked once."""
    tree = Overlapping(SOURCE)
    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    shaped(parallel_state, tree, SOURCE, path)
    root = dummy().print_store_path(path)
    got = parallel_state.eval_expr(
        f"let l = builtins.genList (i: builtins.readFile {root}/hello.txt) 4;"
        " in builtins.deepSeq (builtins.parallel l l) l"
    ).to_json()
    assert json.loads(got) == ["hello\n"] * 4
    assert tree.calls.count("read /hello.txt") == 1, tree.calls


def test_bytes_that_are_no_chunk_of_the_shape_are_refused() -> None:
    from huggorm_bindings import EvalState

    state = EvalState(dummy())
    shape = state.tree_shape(Memory(SOURCE))
    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    mounted = state.mount(Memory(SOURCE), path=path, shape=shape.chunk_hashes())
    with pytest.raises(NixError, match=r"hash to .* are no chunk of the shape shown at"):
        mounted.supply_shape([b"[]"])
    assert mounted.shape_lacking() == shape.chunk_hashes()


def test_a_mount_takes_a_path_or_a_nar_hash() -> None:
    from huggorm_bindings import EvalState

    state = EvalState(dummy())
    shape = state.tree_shape(Memory(SOURCE))
    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    with pytest.raises(ValueError, match="a path or a NAR hash, not both"):
        state.mount(Memory(SOURCE), path=path, nar_hash=shape.nar_hash())
    with pytest.raises(ValueError, match="NAR hash is SHA-256, not sha1"):
        state.mount(Memory(SOURCE), nar_hash=Hash(HashAlgorithm.SHA1, bytes(20)))


class Batched(Calls):
    """`Calls`, with a batch read recorded as one call."""

    def read_files(self, paths: list[str]) -> list[bytes]:
        self.calls.append(f"read_files {' '.join(paths)}")
        return [Memory.read_file(self, path) for path in paths]


# Each way an expression copies a shown tree into the store, and the
# files the copy reads. The filter compares whole paths, so a filter
# shown a path by another name keeps `hello.txt`.
COPIES: list[tuple[str, list[str]]] = [
    (
        '(derivation { name = "x"; system = "x"; builder = "/bin/sh"; src = ./.; }).drvPath',
        ["/default.nix", "/hello.txt", "/sub/x.nix"],
    ),
    ('"${./sub}"', ["/sub/x.nix"]),
    ('"${./hello.txt}"', ["/hello.txt"]),
    ('"${./link}"', []),
    (
        'builtins.path { path = ./.; filter = p: t: p != toString ./. + "/hello.txt"; }',
        ["/default.nix", "/sub/x.nix"],
    ),
]


def copied(state: Any, expr: str, path: Any) -> Any:
    return json.loads(state.eval_expr(expr, dummy().print_store_path(path)).to_json())


@pytest.mark.parametrize(("expr", "files"), COPIES)
def test_a_copy_reads_its_files_in_one_call(tmp_path: pathlib.Path, expr: str, files: list[str]) -> None:
    """Nix reads every file it copies, so a mount that knows the shape
    asks the tree for all of them at once. A file the filter leaves out
    is not read. The copy is the one a mount without a shape makes.
    A store each: a store that holds the copy reads it, not the tree."""
    from huggorm_bindings import EvalState

    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    plain = EvalState(Store(str(tmp_path / "plain")))
    plain.mount(Memory(SOURCE), path=path)
    state = EvalState(Store(str(tmp_path / "shown")))
    tree = Batched(SOURCE)
    shaped(state, tree, SOURCE, path)
    assert copied(state, expr, path) == copied(plain, expr, path)
    batched = [f"read_files {' '.join(files)}"] if files else []
    assert [call for call in tree.calls if call.startswith("read ")] == []
    assert [call for call in tree.calls if call.startswith("read_files")] == batched


def test_a_copy_refuses_a_batch_that_does_not_match_the_shape(tmp_path: pathlib.Path) -> None:
    from huggorm_bindings import EvalState

    class Stale(Batched):
        def read_files(self, paths: list[str]) -> list[bytes]:
            return [b"stale\n" for _ in paths]

    path = dummy().add_accessor_to_store("source", Memory(SOURCE))
    state = EvalState(Store(str(tmp_path / "store")))
    shaped(state, Stale(SOURCE), SOURCE, path)
    with pytest.raises(NixError, match="changed after its tree was shown"):
        copied(state, COPIES[0][0], path)
