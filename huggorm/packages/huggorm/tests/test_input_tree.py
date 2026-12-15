"""An input's tree, fetched and mounted as `fetchTree` mounts it
(nixidae/nixidae#1668).

Every input is a git repository in a temporary directory, and the store
is a chroot store beside it, so nothing reaches the network. Each test
makes its own repository: a new commit has a fingerprint no earlier run
wrote into Nix's fetcher cache.
"""

import asyncio
import dataclasses
import io
import json
import pathlib
import re
import subprocess
import tarfile
import threading
from collections.abc import Awaitable, Callable

import pytest
from conftest import Server

from huggorm import remote, show
from huggorm.session import AsyncSession
from huggorm_bindings import (
    EvalState,
    FileContents,
    FileType,
    Input,
    SourceAccessor,
    Stat,
    Store,
    StorePath,
    TreeShape,
    Verbosity,
    filesystem_accessor,
    get_setting,
    input_from_attrs,
    set_setting,
)
from huggorm_bindings.errors import NixError
from huggorm_dsl.declare import DETERMINATE
from huggorm_generated import AsyncEvalState, AsyncStore

pytestmark = pytest.mark.usefixtures("flakes")

NO_GLOBAL = {"flake-registry": ""}
# Hashing needs no store, and a read-only one refuses the add.
DUMMY = "dummy://?read-only=false"
NIX = "{ answer = import ./answer.nix; files = builtins.attrNames (builtins.readDir ./.); }"


class _Repo:
    def __init__(self, root: pathlib.Path) -> None:
        self.root = root
        root.mkdir(parents=True)
        self.git("init", "--quiet")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=huggorm", "-c", "user.email=huggorm@invalid", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, files: dict[str, str]) -> str:
        for name, text in files.items():
            (self.root / name).write_text(text)
        self.git("add", *files)
        # The repository's own path: two tests committing the same files
        # in one second would make one commit, and a git fingerprint is
        # its revision, so the second test would read the first's cache.
        self.git("commit", "--quiet", "--message", str(self.root))
        return self.git("rev-parse", "HEAD")

    def export(self, rev: str, into: pathlib.Path) -> pathlib.Path:
        """The commit's files on disk, as no git command but `archive`
        writes them: the tree Nix must hash to, from outside Nix."""
        tar = subprocess.run(["git", "archive", rev], cwd=self.root, check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(tar)) as archive:
            archive.extractall(into, filter="data")
        return into


@pytest.fixture
def repo(tmp_path: pathlib.Path) -> _Repo:
    return _Repo(tmp_path / "repo")


@pytest.fixture
def store(tmp_path: pathlib.Path) -> Store:
    return Store(str(tmp_path / "root"))


def _at(repo: _Repo, rev: str | None = None, **attrs: str) -> Input:
    pinned = {} if rev is None else {"rev": rev}
    return input_from_attrs({"type": "git", "url": f"file://{repo.root}", **attrs, **pinned})


def _hashed(repo: _Repo, rev: str, into: pathlib.Path) -> StorePath:
    """The store path of the commit's files, hashed from disk."""
    return Store(DUMMY).add_accessor_to_store("source", filesystem_accessor(repo.export(rev, into)))


def _value(state: EvalState, path: str) -> dict[str, object]:
    """The tree's `default.nix`, evaluated: an attribute set."""
    value: dict[str, object] = json.loads(state.eval_expr(f"import {path}").to_json())
    return value


def test_a_commit_evaluates_from_its_tree(repo: _Repo, store: Store) -> None:
    """The commit's files, and nothing the work tree has beside them:
    not a later change to a tracked file, not an untracked file."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    (repo.root / "answer.nix").write_text("43")
    (repo.root / "untracked.nix").write_text("1")
    state = EvalState(store, NO_GLOBAL)
    mounted = state.mount_input(_at(repo, rev))
    path = store.print_store_path(mounted.path())
    assert _value(state, path) == {"answer": 42, "files": ["answer.nix", "default.nix"]}
    assert mounted.locked_input().to_attrs()["rev"] == rev


def test_a_work_tree_shows_its_tracked_files_as_they_are(repo: _Repo, store: Store) -> None:
    """Without a `rev`, the work tree: a tracked file with its
    uncommitted change, and no untracked file."""
    repo.commit({"default.nix": NIX, "answer.nix": "42"})
    (repo.root / "answer.nix").write_text("43")
    (repo.root / "untracked.nix").write_text("1")
    state = EvalState(store, NO_GLOBAL)
    path = store.print_store_path(state.mount_input(_at(repo)).path())
    assert _value(state, path) == {"answer": 43, "files": ["answer.nix", "default.nix"]}


def test_the_path_is_the_one_the_commit_hashes_to(repo: _Repo, store: Store, tmp_path: pathlib.Path) -> None:
    """Held against the commit's files hashed outside Nix's git code."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    state = EvalState(store, NO_GLOBAL)
    assert state.mount_input(_at(repo, rev)).path() == _hashed(repo, rev, tmp_path / "x")


def _mismatch(error: BaseException) -> tuple[str, str]:
    found = re.search(r"NAR hash mismatch in input '[^']*', expected '([^']*)' but got '([^']*)'", str(error))
    assert found is not None, str(error)
    return found.group(1), found.group(2)


def test_a_wrong_nar_hash_is_refused_as_fetch_tree_refuses_it(repo: _Repo, store: Store) -> None:
    """The oracle is `builtins.fetchTree` on the same input, in a state
    of its own: the same refusal with the same two hashes. Only the
    input's name differs: `fetchTree` adds `shallow=1` to a git input it
    builds from attributes."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    wrong = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    with pytest.raises(NixError) as ours:
        EvalState(store, NO_GLOBAL).mount_input(_at(repo, rev, narHash=wrong))
    with pytest.raises(NixError) as nix:
        EvalState(store, NO_GLOBAL).eval_expr(
            f'builtins.fetchTree {{ type = "git"; url = "file://{repo.root}"; rev = "{rev}"; narHash = "{wrong}"; }}'
        ).to_json()
    assert _mismatch(ours.value) == _mismatch(nix.value)


@pytest.mark.skipif(not DETERMINATE, reason="lazy trees are Determinate's")
def test_a_lazy_tree_mounts_where_no_hash_names_it(repo: _Repo, store: Store, tmp_path: pathlib.Path) -> None:
    """With lazy trees Determinate mounts an input at a random path, so
    the path is not the tree's content address and has to travel beside
    the lock: the reason `mount_input` answers both."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    state = EvalState(store, {**NO_GLOBAL, "lazy-trees": "true"})
    mounted = state.mount_input(_at(repo, rev))
    assert mounted.path() != _hashed(repo, rev, tmp_path / "x")
    assert _value(state, store.print_store_path(mounted.path()))["answer"] == 42


def test_pure_evaluation_refuses_an_unlocked_input(repo: _Repo, store: Store) -> None:
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    pure = EvalState(store, {**NO_GLOBAL, "pure-eval": "true"})
    with pytest.raises(NixError, match="in pure evaluation mode, 'mount_input' doesn't fetch unlocked input"):
        pure.mount_input(_at(repo))
    path = store.print_store_path(pure.mount_input(_at(repo, rev)).path())
    assert _value(pure, path)["answer"] == 42


def test_an_input_marked_final_by_its_caller_is_refused(repo: _Repo, store: Store) -> None:
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    final = input_from_attrs({"type": "git", "url": f"file://{repo.root}", "rev": rev, "__final": True})
    with pytest.raises(NixError, match="is not allowed to use the '__final' attribute"):
        EvalState(store, NO_GLOBAL).mount_input(final)


def test_the_feature_fetch_tree_needs_is_needed_here(repo: _Repo, store: Store) -> None:
    """Without `flakes`, the lane decides: where `builtins.fetchTree`
    is missing, its feature is off, and `mount_input` refuses too."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    source = _at(repo, rev)
    before = get_setting("experimental-features") or ""
    set_setting("experimental-features", "")
    try:
        state = EvalState(store, NO_GLOBAL)
        has_fetch_tree = json.loads(state.eval_expr("builtins ? fetchTree").to_json())
        if has_fetch_tree:
            state.mount_input(source)
        else:
            with pytest.raises(NixError, match="experimental Nix feature 'fetch-tree' is disabled"):
                state.mount_input(source)
    finally:
        set_setting("experimental-features", before)


# -- the tree, without mounting it --------------------------------------


class _Hiding(SourceAccessor):
    """The tree below, less one file."""

    def __init__(self, below: SourceAccessor, hidden: str) -> None:
        super().__init__(below)
        self.hidden = hidden

    def maybe_lstat(self, path: str) -> Stat | None:
        return None if path == self.hidden else super().maybe_lstat(path)

    def read_directory(self, path: str) -> dict[str, FileType | None]:
        entries = super().read_directory(path)
        if path != "/":
            return entries
        return {name: kind for name, kind in entries.items() if f"/{name}" != self.hidden}


def test_a_commit_tree_carries_the_inputs_fingerprint(repo: _Repo, store: Store) -> None:
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    state = EvalState(store, NO_GLOBAL)
    accessor = state.input_accessor(_at(repo, rev))
    locked = state.lock_input(_at(repo, rev))
    assert accessor.fingerprint() is not None
    assert accessor.fingerprint() == locked.fingerprint(store)
    assert locked.to_attrs()["rev"] == rev


@pytest.mark.parametrize("same_state", [False, True], ids=["new-state", "same-state"])
def test_an_edited_work_tree_mounts_again_with_the_edit(repo: _Repo, store: Store, same_state: bool) -> None:
    """A state lives for days, and Nix keeps each fetched input for the
    life of a state and each work tree's file list for the process. Each
    `mount_input` fetches anew, so the edit shows, at a path that names
    the new content."""
    repo.commit({"default.nix": NIX, "answer.nix": "42"})
    first = EvalState(store, NO_GLOBAL)
    before = first.mount_input(_at(repo)).path()
    (repo.root / "answer.nix").write_text("43")
    second = first if same_state else EvalState(store, NO_GLOBAL)
    after = second.mount_input(_at(repo)).path()
    assert after != before
    assert _value(second, store.print_store_path(after))["answer"] == 43


def test_a_branch_locks_to_the_commit_it_points_at(repo: _Repo, store: Store) -> None:
    """`lock_input` answers for the fetch the accessor came from: a
    branch moved since does not move it. The next `input_accessor`
    fetches anew and sees the move."""
    first = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    branch = _at(repo, ref=repo.git("branch", "--show-current"))
    state = EvalState(store, NO_GLOBAL)
    accessor = state.input_accessor(branch)
    second = repo.commit({"answer.nix": "43"})
    assert state.lock_input(branch).to_attrs()["rev"] == first
    assert accessor.read_file("/answer.nix") == b"42"
    assert state.input_accessor(branch).read_file("/answer.nix") == b"43"
    assert state.lock_input(branch).to_attrs()["rev"] == second


def test_the_tree_alone_compares_no_nar_hash(repo: _Repo, store: Store) -> None:
    """The tree is not hashed until it is mounted, so a wrong `narHash`
    passes `input_accessor` and fails `mount_input`."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    wrong = _at(repo, rev, narHash="sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    state = EvalState(store, NO_GLOBAL)
    assert state.input_accessor(wrong).read_file("/answer.nix") == b"42"
    with pytest.raises(NixError, match="NAR hash mismatch"):
        state.mount_input(wrong)


def test_a_subclass_over_a_commit_tree_has_no_fingerprint(repo: _Repo, store: Store, tmp_path: pathlib.Path) -> None:
    """A subclass may hide a file, so it must not name the commit. If it
    did, hashing it would write its own hash under the commit's
    fingerprint into the fetcher cache, and the commit's next mount
    would land at the subclass's path. Hashed first, then the commit."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    hiding = _Hiding(EvalState(store, NO_GLOBAL).input_accessor(_at(repo, rev)), "/answer.nix")
    state = EvalState(store, NO_GLOBAL)
    hidden_at = state.mount(hiding).path()
    commit_at = EvalState(store, NO_GLOBAL).mount_input(_at(repo, rev)).path()
    expected = _hashed(repo, rev, tmp_path / "x")
    assert hidden_at != expected
    assert commit_at == expected, "the subclass's hash was cached under the commit's fingerprint"
    assert hiding.fingerprint() is None


async def test_a_server_fetches_and_mounts_an_input_for_a_client(
    repo: _Repo, tmp_path: pathlib.Path, server: Server
) -> None:
    """The server fetches: the client names the input and reads nothing
    back, so it runs without the callbacks flag. The input crosses as
    its attributes and the answer as its parts."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    async with remote.connect(server.path) as client:
        store = await client.acquire(AsyncStore, str(tmp_path / "root"))
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        mounted = await state.mount_input(_at(repo, rev))
        assert mounted.locked_input().to_attrs()["rev"] == rev
        assert (await state.lock_input(_at(repo, rev))).to_attrs()["rev"] == rev
        entry = f"{await store.print_store_path(mounted.path())}/default.nix"
        got = json.loads(await (await state.eval_file(entry)).to_json())
    assert got == {"answer": 42, "files": ["answer.nix", "default.nix"]}


async def test_a_servers_tree_does_not_cross_to_a_client(repo: _Repo, tmp_path: pathlib.Path, server: Server) -> None:
    """A tree is the process's own object; a client gets the refusal the
    build wrote, not a handle that fails later."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    async with remote.connect(server.path) as client:
        store = await client.acquire(AsyncStore, str(tmp_path / "root"))
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        with pytest.raises(Exception, match="SourceAccessor crosses only from a client"):
            await state.input_accessor(_at(repo, rev))


class _Counted(SourceAccessor):
    """Nix's accessor, with each call it answers written down."""

    def __init__(self, below: SourceAccessor) -> None:
        super().__init__(below)
        self.calls: list[str] = []

    def maybe_lstat(self, path: str) -> Stat | None:
        self.calls.append(f"lstat {path}")
        return super().maybe_lstat(path)

    def read_directory(self, path: str) -> dict[str, FileType | None]:
        self.calls.append(f"list {path}")
        return super().read_directory(path)

    def read_link(self, path: str) -> str:
        self.calls.append(f"link {path}")
        return super().read_link(path)

    def read_file(self, path: str) -> bytes:
        self.calls.append(f"read {path}")
        return super().read_file(path)


def _counted(tree: show.Tree) -> tuple[show.Tree, _Counted]:
    counted = _Counted(tree.accessor)
    return dataclasses.replace(tree, accessor=counted), counted


async def _evaluated(state: AsyncEvalState, store: AsyncStore, path: StorePath) -> object:
    entry = f"{await store.print_store_path(path)}/default.nix"
    return json.loads(await (await state.eval_file(entry)).to_json())


def _dirty(repo: _Repo) -> None:
    """A commit, then an edit to one tracked file and an untracked file.
    Each file holds the repository's path, so no other test's tree has
    the same store path."""
    repo.commit({"default.nix": NIX, "answer.nix": "42", "salt.nix": f'"{repo.root}"'})
    (repo.root / "answer.nix").write_text("43")
    (repo.root / "untracked.nix").write_text("1")


async def test_a_work_tree_shows_on_a_server_as_the_server_would_mount_it(
    repo: _Repo, tmp_path: pathlib.Path, callback_server: Server
) -> None:
    """The client fetches and describes its work tree, and the server
    mounts it at the path its own `mount_input` would: the edit is in,
    the untracked file is not. The mount reads nothing back; evaluating
    reads only the contents of the files evaluated."""
    _dirty(repo)
    oracle = EvalState(Store(str(tmp_path / "oracle")), NO_GLOBAL).mount_input(_at(repo))
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        tree, counted = _counted(await show.fetched(local.eval(local.store(), NO_GLOBAL), _at(repo)))
        store = await client.acquire(AsyncStore, DUMMY)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        shown = await show.show(state, tree)
        assert counted.calls == []
        got = await _evaluated(state, store, shown.path)
    assert got == {"answer": 43, "files": ["answer.nix", "default.nix", "salt.nix"]}
    assert sorted(counted.calls) == ["read /answer.nix", "read /default.nix"]
    assert shown.path == oracle.path()
    assert shown.locked.to_attrs()["narHash"] == tree.shape.nar_hash().sri()


async def test_a_server_with_another_store_directory_names_its_own_path(
    repo: _Repo, tmp_path: pathlib.Path, callback_server: Server
) -> None:
    """A store path holds its store directory in its hash, so the client
    sends the NAR hash and the server's store makes the path: the one
    the server's own `mount_input` gives, not the client's."""
    _dirty(repo)
    elsewhere = "dummy://?read-only=false&store=/elsewhere/store"
    here = EvalState(Store(str(tmp_path / "oracle")), NO_GLOBAL).mount_input(_at(repo)).path()
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        tree = await show.fetched(local.eval(local.store(), NO_GLOBAL), _at(repo))
        store = await client.acquire(AsyncStore, elsewhere)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        shown = await show.show(state, tree)
        printed = await store.print_store_path(shown.path)
        got = await _evaluated(state, store, shown.path)
        theirs = (await (await client.acquire(AsyncEvalState, store, NO_GLOBAL)).mount_input(_at(repo))).path()
    assert printed.startswith("/elsewhere/store/")
    assert shown.path == theirs
    assert shown.path != here
    assert got == {"answer": 43, "files": ["answer.nix", "default.nix", "salt.nix"]}


async def test_without_its_shape_a_tree_is_read_through_to_hash_it(repo: _Repo, callback_server: Server) -> None:
    """The control for the test above: the same tree mounted with no
    shape is read over the link, every file, to hash it."""
    _dirty(repo)
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        tree, counted = _counted(await show.fetched(local.eval(local.store(), NO_GLOBAL), _at(repo)))
        store = await client.acquire(AsyncStore, DUMMY)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        await state.mount(tree.accessor)
    assert {"read /answer.nix", "read /default.nix", "read /salt.nix"} <= set(counted.calls)


async def test_after_an_edit_the_server_reads_only_the_edited_file(repo: _Repo, callback_server: Server) -> None:
    """The headline of nixidae/nixidae#1668 step 2. An edit moves the tree
    to a new path, and the server answers every unchanged file with the
    bytes it read for the last one."""
    _dirty(repo)
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        client_state = local.eval(local.store(), NO_GLOBAL)
        store = await client.acquire(AsyncStore, DUMMY)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        first = await show.show(state, (await show.fetched(client_state, _at(repo))))
        assert (await _evaluated(state, store, first.path)) == {
            "answer": 43,
            "files": ["answer.nix", "default.nix", "salt.nix"],
        }
        (repo.root / "answer.nix").write_text("44")
        tree, counted = _counted(await show.fetched(client_state, _at(repo)))
        second = await show.show(state, tree)
        got = await _evaluated(state, store, second.path)
    assert second.path != first.path
    assert got == {"answer": 44, "files": ["answer.nix", "default.nix", "salt.nix"]}
    assert counted.calls == ["read /answer.nix"]


async def test_a_file_edited_after_its_tree_was_shown_is_refused(repo: _Repo, callback_server: Server) -> None:
    """The path names the tree as it was described. A work tree is live,
    so a file edited after that is not the tree's any more."""
    _dirty(repo)
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        tree = await show.fetched(local.eval(local.store(), NO_GLOBAL), _at(repo))
        store = await client.acquire(AsyncStore, DUMMY)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        shown = await show.show(state, tree)
        (repo.root / "answer.nix").write_text("44")
        with pytest.raises(NixError, match=r"'/answer\.nix' in '.*' changed after its tree was shown"):
            await _evaluated(state, store, shown.path)


async def test_a_tree_that_is_not_the_narhash_its_input_names_is_refused(repo: _Repo) -> None:
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    wrong = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    async with AsyncSession(DUMMY) as local:
        state = local.eval(local.store(), NO_GLOBAL)
        with pytest.raises(NixError) as refused:
            await show.fetched(state, _at(repo, rev, narHash=wrong))
        right = (await show.fetched(state, _at(repo, rev))).shape.nar_hash().sri()
    assert _mismatch(refused.value) == (wrong, right)


@pytest.mark.parametrize(
    ("attrs", "here"),
    [
        pytest.param({"type": "path", "path": "/x"}, True, id="path"),
        pytest.param({"type": "git", "url": "file:///x"}, True, id="git-file"),
        pytest.param({"type": "tarball", "url": "file:///x.tar.gz"}, True, id="tarball-file"),
        pytest.param({"type": "github", "owner": "o", "repo": "r"}, False, id="github"),
        pytest.param({"type": "git", "url": "https://example.invalid/r"}, False, id="git-https"),
        pytest.param({"type": "tarball", "url": "https://example.invalid/x.tar.gz"}, False, id="tarball-https"),
    ],
)
def test_an_input_on_this_machines_disk_is_one_with_a_file_url(attrs: dict[str, str], here: bool) -> None:
    assert show.on_this_machine(input_from_attrs({**attrs})) is here


async def test_a_server_fetches_what_it_can_reach_and_a_local_state_fetches_everything(
    repo: _Repo, server: Server
) -> None:
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    forge = input_from_attrs({"type": "github", "owner": "o", "repo": "r"})
    async with AsyncSession(DUMMY) as local, remote.connect(server.path) as client:
        here = local.eval(local.store(), NO_GLOBAL)
        far = await client.acquire(AsyncEvalState, await client.acquire(AsyncStore, DUMMY), NO_GLOBAL)
        assert show.form_for(here, _at(repo, rev)) is show.Form.FETCH
        assert show.form_for(here, forge) is show.Form.FETCH
        assert show.form_for(far, _at(repo, rev)) is show.Form.CALLBACKS
        assert show.form_for(far, forge) is show.Form.FETCH


async def test_each_form_mounts_the_same_tree(repo: _Repo, tmp_path: pathlib.Path, callback_server: Server) -> None:
    """In process Nix mounts the work tree itself; on a server the
    client shows it through callbacks, or, told to, the server fetches
    it from the disk the two share here. One path, one value."""
    _dirty(repo)
    oracle = EvalState(Store(str(tmp_path / "oracle")), NO_GLOBAL).mount_input(_at(repo)).path()
    # Chroot stores: Nix 2.34's `mount_input` copies the tree into one.
    async with (
        AsyncSession(str(tmp_path / "here")) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        here = local.eval(local.store(), NO_GLOBAL)
        in_process = await show.mounted(here, _at(repo))
        values = []
        shown = []
        for form in (None, show.Form.FETCH, show.Form.CONTENTS):
            store = await client.acquire(AsyncStore, str(tmp_path / f"far-{form}"))
            far = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
            shown.append(await show.mounted(far, _at(repo), here=here, form=form))
            values.append(await _evaluated(far, store, shown[-1].path))
        through_callbacks, fetched_there, sent = shown
    assert in_process.path == through_callbacks.path == fetched_there.path == sent.path == oracle
    assert in_process.locked.to_attrs() == through_callbacks.locked.to_attrs() == sent.locked.to_attrs()
    assert in_process.mount is None and fetched_there.mount is None
    assert through_callbacks.mount is not None and through_callbacks.sent is None
    assert sent.sent is not None
    assert (sent.sent.files, sent.sent.kept) == (3, 3)
    assert values == [{"answer": 43, "files": ["answer.nix", "default.nix", "salt.nix"]}] * 3


async def test_a_sent_tree_evaluates_with_no_read_back(repo: _Repo, callback_server: Server) -> None:
    """The headline of nixidae/nixidae#1668 step 4: the client sends the
    bytes the state lacks in one transfer, and evaluating calls back for
    none of them. After an edit only the edited file is sent."""
    _dirty(repo)
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        client_state = local.eval(local.store(), NO_GLOBAL)
        store = await client.acquire(AsyncStore, DUMMY)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        tree, counted = _counted(await show.fetched(client_state, _at(repo)))
        first = await show.show(state, tree, send=True)
        assert sorted(counted.calls) == ["read /answer.nix", "read /default.nix", "read /salt.nix"]
        counted.calls.clear()
        assert (await _evaluated(state, store, first.path)) == {
            "answer": 43,
            "files": ["answer.nix", "default.nix", "salt.nix"],
        }
        assert counted.calls == []
        (repo.root / "answer.nix").write_text("44")
        tree, counted = _counted(await show.fetched(client_state, _at(repo)))
        second = await show.show(state, tree, send=True)
        assert counted.calls == ["read /answer.nix"]
        counted.calls.clear()
        got = await _evaluated(state, store, second.path)
    assert got == {"answer": 44, "files": ["answer.nix", "default.nix", "salt.nix"]}
    assert counted.calls == []
    assert first.sent is not None
    assert (first.sent.files, first.sent.kept) == (3, 3)
    assert second.sent == show.Sent(files=1, size=2, kept=1)


async def test_a_recorded_read_set_reaches_a_new_state_in_one_step(
    repo: _Repo, callback_server: Server, tmp_path: pathlib.Path
) -> None:
    """nixidae/nixidae#1710: the client records what an evaluation read,
    and its next show to a new state sends those files before the
    evaluator asks, so it reads none back. A file no evaluation read
    stays unsent, and a file edited since is sent as it is now. Shown
    without the record, the same state reads each file back."""
    _dirty(repo)
    reads = show.Reads.of(_at(repo), tmp_path / "reads")
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        here = local.eval(local.store(), NO_GLOBAL)
        store = await client.acquire(AsyncStore, DUMMY)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        tree, counted = _counted(await show.fetched(here, _at(repo)))
        first = await show.show(state, tree, reads=await reads.load())
        await _evaluated(state, store, first.path)
        assert sorted(counted.calls) == ["read /answer.nix", "read /default.nix"]
        assert await show.remember(reads, tree, first) == {"/answer.nix", "/default.nix"}

        (repo.root / "answer.nix").write_text("44")
        tree, counted = _counted(await show.fetched(here, _at(repo)))
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        second = await show.show(state, tree, reads=await reads.load())
        assert sorted(counted.calls) == ["read /answer.nix", "read /default.nix"]
        counted.calls.clear()
        got = await _evaluated(state, store, second.path)
        assert counted.calls == []

        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        unrecorded = await show.show(state, tree)
        await _evaluated(state, store, unrecorded.path)
    assert got == {"answer": 44, "files": ["answer.nix", "default.nix", "salt.nix"]}
    assert second.sent == show.Sent(files=2, size=len(NIX) + 2, kept=2)
    assert sorted(counted.calls) == ["read /answer.nix", "read /default.nix"]


async def test_a_new_state_of_the_same_principal_holds_what_an_earlier_one_read(
    repo: _Repo, contents_server: Server, callback_server: Server
) -> None:
    """nixidae/nixidae#1710: the server keeps file contents per principal,
    so a state a later connection opens reads nothing back and is sent
    nothing, no chunk of the tree's shape either (nixidae/nixidae#1707),
    with no record on the client. A server that keeps none sends the
    files and the shape again."""
    _dirty(repo)
    async with AsyncSession(DUMMY) as local:
        here = local.eval(local.store(), NO_GLOBAL)
        tree, counted = _counted(await show.fetched(here, _at(repo)))
        results, sent, shapes = [], [], []
        for server in (contents_server, contents_server, callback_server, callback_server):
            async with remote.connect(server.path, experimental_callbacks=True) as client:
                store = await client.acquire(AsyncStore, DUMMY)
                state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
                counted.calls.clear()
                shown = await show.show(state, tree, send=True)
                results.append((await _evaluated(state, store, shown.path), sorted(counted.calls)))
                sent.append(shown.sent)
                shapes.append(shown.shape)
    assert len({json.dumps(got) for got, _ in results}) == 1
    assert [calls for _, calls in results] == [results[0][1], [], results[0][1], results[0][1]]
    assert results[0][1]
    assert sent[1] == show.Sent(files=0, size=0, kept=0)
    assert sent[3] == sent[0]
    whole = sum(map(len, tree.shape.chunks()))
    assert shapes == [whole, 0, whole, whole]


async def test_a_remote_caller_cannot_pass_its_own_file_contents(
    contents_server: Server, tmp_path: pathlib.Path
) -> None:
    async with remote.connect(contents_server.path) as client:
        store = await client.acquire(AsyncStore, DUMMY)
        with pytest.raises(TypeError, match="the server supplies the FileContents"):
            await client.acquire(AsyncEvalState, store, NO_GLOBAL, None, FileContents(tmp_path, 1))


async def test_a_record_adds_what_was_read_and_drops_what_is_gone(repo: _Repo, tmp_path: pathlib.Path) -> None:
    """Another expression's reads stay recorded; a file the tree no
    longer has drops out."""
    repo.commit({"default.nix": "import ./answer.nix", "answer.nix": "42", "unread.nix": "1"})
    reads = show.Reads.of(_at(repo), tmp_path / "reads")
    await reads.save(["/gone.nix", "/unread.nix"])
    async with AsyncSession(DUMMY) as local:
        store = local.store()
        state = local.eval(store, NO_GLOBAL)
        tree = await show.fetched(state, _at(repo))
        shown = await show.show(state, tree)
        assert await _evaluated(state, store, shown.path) == 42
        record = await show.remember(reads, tree, shown)
    assert record == await reads.load() == {"/answer.nix", "/default.nix", "/unread.nix"}


async def test_a_file_not_sent_is_read_through_the_tree(repo: _Repo, callback_server: Server) -> None:
    """The control for the test above: a file the state lacks and was
    not sent is read back, and only that one."""
    _dirty(repo)
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        tree, counted = _counted(await show.fetched(local.eval(local.store(), NO_GLOBAL), _at(repo)))
        store = await client.acquire(AsyncStore, DUMMY)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        shown = await show.show(state, tree)
        assert shown.mount is not None
        assert await shown.mount.supply([NIX.encode()]) == 1
        got = await _evaluated(state, store, shown.path)
    assert got == {"answer": 43, "files": ["answer.nix", "default.nix", "salt.nix"]}
    assert counted.calls == ["read /answer.nix"]


async def test_bytes_that_are_no_shown_file_are_refused(repo: _Repo, callback_server: Server) -> None:
    _dirty(repo)
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        tree = await show.fetched(local.eval(local.store(), NO_GLOBAL), _at(repo))
        state = await client.acquire(AsyncEvalState, await client.acquire(AsyncStore, DUMMY), NO_GLOBAL)
        shown = await show.show(state, tree)
        assert shown.mount is not None
        lacking = await shown.mount.lacking()
        with pytest.raises(NixError, match=r"bytes that hash to [0-9a-f]{64} are no file shown at"):
            await shown.mount.supply([b"not a file of the tree"])
        assert await shown.mount.lacking() == lacking


class _NeedsTheLoop(SourceAccessor):
    """Nix's accessor, whose `read_file` returns only once the loop has
    run a callback the read posted: never while the read holds the loop."""

    def __init__(self, below: SourceAccessor, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__(below)
        self.loop = loop
        self.read_on_loop: list[str] = []

    def read_file(self, path: str) -> bytes:
        ran = threading.Event()
        self.loop.call_soon_threadsafe(ran.set)
        if not ran.wait(timeout=5):
            self.read_on_loop.append(path)
        return super().read_file(path)


async def test_sending_reads_the_tree_off_the_loop(repo: _Repo, callback_server: Server) -> None:
    """nixidae/nixidae#1688: the client reads the files it sends on the
    shared pool, and the loop runs while each read waits."""
    _dirty(repo)
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        tree = await show.fetched(local.eval(local.store(), NO_GLOBAL), _at(repo))
        waiting = _NeedsTheLoop(tree.accessor, asyncio.get_running_loop())
        state = await client.acquire(AsyncEvalState, await client.acquire(AsyncStore, DUMMY), NO_GLOBAL)
        shown = await show.show(state, dataclasses.replace(tree, accessor=waiting), send=True)
    assert shown.sent is not None and shown.sent.files == 3
    assert waiting.read_on_loop == []


async def test_a_callback_reads_the_tree_off_the_loop(repo: _Repo, callback_server: Server) -> None:
    """nixidae/nixidae#1688: the client answers a server's read on the
    shared pool, and the loop runs while the read waits."""
    _dirty(repo)
    async with (
        AsyncSession(DUMMY) as local,
        remote.connect(callback_server.path, experimental_callbacks=True) as client,
    ):
        tree = await show.fetched(local.eval(local.store(), NO_GLOBAL), _at(repo))
        waiting = _NeedsTheLoop(tree.accessor, asyncio.get_running_loop())
        store = await client.acquire(AsyncStore, DUMMY)
        state = await client.acquire(AsyncEvalState, store, NO_GLOBAL)
        shown = await show.show(state, dataclasses.replace(tree, accessor=waiting))
        got = await _evaluated(state, store, shown.path)
    assert got == {"answer": 43, "files": ["answer.nix", "default.nix", "salt.nix"]}
    assert waiting.read_on_loop == []


async def test_callbacks_need_a_state_in_this_process(repo: _Repo, callback_server: Server) -> None:
    repo.commit({"default.nix": NIX, "answer.nix": "42"})
    async with remote.connect(callback_server.path, experimental_callbacks=True) as client:
        far = await client.acquire(AsyncEvalState, await client.acquire(AsyncStore, DUMMY), NO_GLOBAL)
        for form in (None, show.Form.CONTENTS):
            with pytest.raises(ValueError, match=f"in form {form or 'callbacks'} needs a state in this process"):
                await show.mounted(far, _at(repo), form=form)


Mounter = Callable[[AsyncEvalState, Input], Awaitable[StorePath]]


async def _by_mount_input(state: AsyncEvalState, source: Input) -> StorePath:
    return (await state.mount_input(source)).path()


async def _by_mount(state: AsyncEvalState, source: Input) -> StorePath:
    return await (await state.mount(await state.input_accessor(source))).path()


@pytest.mark.parametrize(
    "mounter",
    [
        # Nix's own accessor, mounted by Nix.
        pytest.param(_by_mount_input, id="mount_input"),
        # huggorm's wrapper over it: the case that needs the fingerprint
        # forwarded, which `mount_input` alone cannot show.
        pytest.param(_by_mount, id="mount"),
    ],
)
async def test_a_commit_is_hashed_once(repo: _Repo, tmp_path: pathlib.Path, mounter: Mounter) -> None:
    """The second mount of a commit, on a new state, hits Nix's fetcher
    cache: no `hashing` or `copying` activity names the tree."""
    rev = repo.commit({"default.nix": NIX, "answer.nix": "42"})
    async with AsyncSession(str(tmp_path / "root")) as session:
        store = session.store()
        paths: list[StorePath] = []
        work: list[list[str]] = []
        for _ in range(2):
            state = session.eval(store, NO_GLOBAL)
            async with session.capture(state, level=Verbosity.CHATTY) as caught:
                paths.append(await mounter(state, _at(repo, rev)))
            work.append([r.text() for r in caught.records if re.match(r"(hashing|copying) '«git\+file", r.text())])
    assert paths[0] == paths[1]
    assert len(work[0]) == 1, f"the first mount hashes the commit once: {work[0]}"
    assert work[1] == []


def _same(kept: TreeShape, fresh: TreeShape) -> bool:
    return (kept.nar_hash(), kept.hashes(), kept.chunks(), kept.chunk_hashes()) == (
        fresh.nar_hash(),
        fresh.hashes(),
        fresh.chunks(),
        fresh.chunk_hashes(),
    )


async def test_a_work_tree_described_before_is_not_read_again(repo: _Repo, tmp_path: pathlib.Path) -> None:
    """nixidae/nixidae#1708: the shape is kept under the fingerprint Nix's
    fetcher cache keys on. An edit, a deletion or a mode change is a new
    tree; undoing it is the old one again. Each kept shape is the one a
    fresh describe gives."""
    repo.commit({"default.nix": NIX, "answer.nix": "42", "salt.nix": f'"{repo.root}"'})
    shapes = show.shapes_at(tmp_path / "shapes")
    answer = repo.root / "answer.nix"
    steps: list[tuple[str, Callable[[], object]]] = [
        ("clean", lambda: None),
        ("again", lambda: None),
        ("edited", lambda: answer.write_text("43")),
        ("edited again", lambda: None),
        ("reverted", lambda: answer.write_text("42")),
        ("deleted", answer.unlink),
        ("restored", lambda: answer.write_text("42")),
        ("executable", lambda: answer.chmod(0o755)),
        ("not executable", lambda: answer.chmod(0o644)),
    ]
    kept = {}
    async with AsyncSession(DUMMY) as local:
        here = local.eval(local.store(), NO_GLOBAL)
        for name, step in steps:
            step()
            tree = await show.fetched(here, _at(repo), shapes)
            fresh = await here.tree_shape(tree.accessor)
            assert not fresh.kept()
            assert _same(tree.shape, fresh), name
            kept[name] = tree.shape.kept()
    assert kept == {
        "clean": False,
        "again": True,
        "edited": False,
        "edited again": True,
        "reverted": True,
        "deleted": False,
        "restored": True,
        "executable": False,
        "not executable": True,
    }


@pytest.mark.parametrize("output", ["coerce_to_string", "to_json"])
def test_a_fetched_tree_exists_once_its_path_leaves_the_evaluator(
    store: Store, tmp_path: pathlib.Path, output: str
) -> None:
    """A fetch on 2.35 mounts the tree without writing it, and
    Determinate's lazy trees mount it at a virtual path. A path that
    leaves the evaluator names the tree in the store, as after `nix eval`
    (nixidae/nixidae#1337). Before: the path printed, and no such path
    was valid."""
    tarball = tmp_path / "tree.tar.gz"
    with tarfile.open(tarball, "w:gz") as archive:
        data = b"42\n"
        member = tarfile.TarInfo("tree/answer.nix")
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))
    state = EvalState(store, {**NO_GLOBAL, "lazy-trees": "true"} if DETERMINATE else NO_GLOBAL)
    value = state.eval_expr(f'builtins.fetchTarball "file://{tarball}"')
    text = value.coerce_to_string() if output == "coerce_to_string" else json.loads(value.to_json())
    assert store.is_valid_path(store.parse_store_path(text)), text
