"""
Write the `flake.lock` of each source from nixidae's own, or check them.

A source's flake has a `nixidae` input, and builds its own directory against
its siblings there. Its other inputs, such as `nixpkgs`, carry a name the
root lock has, and take that node's revision. So a source builds the same
derivations alone as it does here. nixidae/nixidae#4.

A commit cannot name itself: its hash is not known until it exists. So the
locks name the commit under them, and land as a commit of their own that
changes nothing else. A source at that commit then builds against siblings
with the same code as its own.

    lock-subtrees              lock to the commit under the working copy,
                               and commit the locks with jj or git
    lock-subtrees --check      exit 1 unless every lock names a commit that
                               only lock files have changed since
    lock-subtrees --check REV  the same, for REV
    lock-subtrees --pre-push   git's pre-push hook (nix/githooks/pre-push)

In a jj workspace, default or not, the commit under the working copy is
`@-`, and REV is a revset. In a git checkout without jj, such as CI's, they
are HEAD and a git revision. nixidae/nixidae#18.

`--pre-push` reads git's pre-push lines on stdin. A push to `main` must move
it forward, and the pushed commit must pass the first half of `--check`:
every lock names a commit that only lock files changed since. It runs git
only, no nix, because a push must not wait on the daemon. CI's `--check` also
compares each lock with what lock-subtrees writes.

A source is a member in `nix/members.nix` with a `flake.nix`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

OWNER: Final = "nixidae"
REPO: Final = "nixidae"
LOCK: Final = "flake.lock"
MAIN: Final = "refs/heads/main"

type Lock = dict[str, Any]


class Vcs(StrEnum):
    JJ = "jj"
    GIT = "git"


@dataclass(frozen=True)
class Workspace:
    vcs: Vcs
    root: Path
    # The git repository that holds the commits. A secondary jj workspace has
    # no `.git`; its commits are in the repository `jj git root` names.
    git_dir: Path


def run(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"lock-subtrees: {' '.join(args)} failed with exit {done.returncode}:\n{done.stderr.strip()}")
    return done.stdout.strip()


def jj(ws: Workspace, *args: str) -> str:
    # jj reads and prints paths relative to the current directory, not to -R.
    return run("jj", "--no-pager", "--color=never", "-R", str(ws.root), *args, cwd=ws.root)


def git(ws: Workspace, *args: str) -> str:
    return run("git", "--git-dir", str(ws.git_dir), *args)


def git_ok(ws: Workspace, *args: str) -> str | None:
    """`git`, with `None` for a nonzero exit: an absent path or commit."""
    done = subprocess.run(["git", "--git-dir", str(ws.git_dir), *args], capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else None


def workspace(start: Path) -> Workspace:
    """The jj workspace or git checkout that holds `start`. The nearest marker wins."""
    start = start.resolve()
    for directory in (start, *start.parents):
        if (directory / ".jj").is_dir():
            root = Path(run("jj", "--no-pager", "-R", str(directory), "root"))
            return Workspace(Vcs.JJ, root, Path(run("jj", "--no-pager", "-R", str(root), "git", "root")))
        if (directory / ".git").exists():
            return git_checkout(directory)
    raise SystemExit(f"lock-subtrees: {start} is in no jj workspace and no git checkout: no .jj or .git above it")


def git_checkout(start: Path) -> Workspace:
    """
    The git checkout that holds `start`, ignoring jj. A colocated jj
    workspace is a git worktree too, and its commits are in that store.
    """
    root = Path(run("git", "-C", str(start), "rev-parse", "--show-toplevel"))
    return Workspace(Vcs.GIT, root, Path(run("git", "-C", str(root), "rev-parse", "--absolute-git-dir")))


def one_commit(revset: str, out: str) -> str:
    commits = out.splitlines()
    if len(commits) != 1:
        raise SystemExit(f"lock-subtrees: {revset} is {len(commits)} commits; the locks name exactly one")
    return commits[0]


def resolve(ws: Workspace, rev: str) -> str:
    """The commit id of `rev`: a revset in a jj workspace, a git revision in a git checkout."""
    if ws.vcs is Vcs.JJ:
        return one_commit(rev, jj(ws, "log", "--no-graph", "-r", rev, "-T", 'commit_id ++ "\\n"'))
    return git(ws, "rev-parse", "--verify", f"{rev}^{{commit}}")


def head(ws: Workspace) -> str:
    """The commit under the working copy."""
    return resolve(ws, "@-" if ws.vcs is Vcs.JJ else "HEAD")


def uncommitted(ws: Workspace) -> list[str]:
    """Changes the working copy holds over `head`, other than locks."""
    if ws.vcs is Vcs.JJ:
        changed = jj(ws, "diff", "-r", "@", "--name-only").splitlines()
    else:
        changed = run("git", "-C", str(ws.root), "status", "--porcelain").splitlines()
    return [line for line in changed if not line.endswith("/" + LOCK)]


def nix_json(expr: str) -> Any:
    return json.loads(run("nix", "eval", "--impure", "--json", "--expr", expr))


def sources(root: Path) -> list[str]:
    members = nix_json(f"builtins.attrNames (import {root}/nix/members.nix)")
    return [name for name in members if (root / name / "flake.nix").exists()]


def tree_sources(ws: Workspace, rev: str) -> list[str]:
    """
    The top-level directories with a `flake.nix` at `rev`. The same set as
    `sources` on 2026-11-30, without nix; CI's `--check` uses `sources`.
    """
    directories = git(ws, "ls-tree", "-d", "--name-only", rev).splitlines()
    if not directories:
        return []
    flakes = git(ws, "ls-tree", "--name-only", rev, "--", *(f"{d}/flake.nix" for d in directories))
    return [path.split("/")[0] for path in flakes.splitlines()]


def declared(root: Path, name: str) -> dict[str, Any]:
    """Each input of the source's flake.nix: its parsed reference, and whether it is a flake."""
    expr = (
        f"builtins.mapAttrs (_: i: {{ original = builtins.parseFlakeRef i.url; flake = i.flake or true; }})"
        f" (import {root}/{name}/flake.nix).inputs"
    )
    return nix_json(expr)


def fetched(ws: Workspace, rev: str) -> dict[str, Any]:
    """
    The narHash and lastModified of nixidae at `rev`, from the local
    repository. A `github:` fetch of the same revision gives the same narHash.
    """
    expr = f'builtins.fetchTree {{ type = "git"; url = "file://{ws.git_dir}"; rev = "{rev}"; }}'
    return nix_json(f"{{ inherit ({expr}) narHash lastModified; }}")


def subtree_lock(root_lock: Lock, inputs: dict[str, Any], rev: str, meta: dict[str, Any]) -> Lock:
    root_inputs = root_lock["nodes"][root_lock["root"]]["inputs"]
    nodes: dict[str, Any] = {}
    for name, spec in inputs.items():
        if name == REPO:
            locked = {
                "lastModified": meta["lastModified"],
                "narHash": meta["narHash"],
                "owner": OWNER,
                "repo": REPO,
                "rev": rev,
                "type": "github",
            }
        elif name in root_inputs:
            locked = root_lock["nodes"][root_inputs[name]]["locked"]
        else:
            raise SystemExit(f"input {name!r} is neither nixidae nor a name in nixidae's flake.lock")
        # A flake input gets no nodes of its own inputs here: nixpkgs has none,
        # and nixidae's other pins are all `flake = false`.
        nodes[name] = {"locked": locked, "original": spec["original"]}
        if not spec["flake"]:
            nodes[name]["flake"] = False
    nodes["root"] = {"inputs": {name: name for name in inputs}}
    return {"nodes": nodes, "root": "root", "version": root_lock["version"]}


def render(lock: Lock) -> str:
    # The layout nix writes, so `nix flake lock` in a clone changes nothing.
    return json.dumps(lock, indent=2, sort_keys=True) + "\n"


def wanted(root: Path, name: str, rev: str, meta: dict[str, Any]) -> str:
    root_lock = json.loads((root / LOCK).read_text())
    return render(subtree_lock(root_lock, declared(root, name), rev, meta))


def commit_locks(ws: Workspace, message: str, written: list[str]) -> None:
    if ws.vcs is Vcs.JJ:
        jj(ws, "commit", "-m", message, *written)
        return
    run("git", "-C", str(ws.root), "add", "--", *written)
    run("git", "-C", str(ws.root), "commit", "--quiet", "-m", message, "--", *written)


def write(ws: Workspace) -> int:
    pending = uncommitted(ws)
    if pending:
        under = "@-, and these are in @" if ws.vcs is Vcs.JJ else "HEAD, and these are uncommitted"
        print(f"lock-subtrees: commit the work first; the locks name {under}:", file=sys.stderr)
        print("\n".join(pending), file=sys.stderr)
        return 1
    rev = head(ws)
    meta = fetched(ws, rev)
    written = []
    for name in sources(ws.root):
        path = ws.root / name / LOCK
        text = wanted(ws.root, name, rev, meta)
        if not path.exists() or path.read_text() != text:
            path.write_text(text)
            written.append(f"{name}/{LOCK}")
    if not written:
        print(f"lock-subtrees: every lock already names {rev[:12]}")
        return 0
    # The `locks()` revset alias matches this text; keep it the same for jj and git.
    message = f"Lock the sources at nixidae {rev[:12]}\n\nWritten by lock-subtrees."
    commit_locks(ws, message, written)
    print(f"lock-subtrees: committed {len(written)} locks at {rev[:12]}")
    return 0


def pinned(ws: Workspace, name: str, at: str) -> tuple[str | None, str | None]:
    """The source's lock text at commit `at`, and the nixidae revision it names."""
    text = git_ok(ws, "show", f"{at}:{name}/{LOCK}")
    if text is None:
        return None, None
    return text, json.loads(text)["nodes"][REPO]["locked"]["rev"]


def stale(ws: Workspace, at: str, rev: str) -> list[str]:
    """Files other than the source locks that changed between `rev` and `at`."""
    changed = git(ws, "diff", "--name-only", rev, at).splitlines()
    return [p for p in changed if not (p.endswith("/" + LOCK) and p.count("/") == 1)]


def check(ws: Workspace, at: str) -> int:
    failed = 0
    for name in sources(ws.root):
        text, rev = pinned(ws, name, at)
        if text is None or rev is None:
            print(f"{name}: no {LOCK}")
            failed = 1
            continue
        changed = stale(ws, at, rev)
        if changed:
            print(f"{name}: locked at {rev[:12]}, and {len(changed)} files changed since, such as {changed[0]}")
            failed = 1
        elif text != wanted(ws.root, name, rev, fetched(ws, rev)):
            print(f"{name}: {LOCK} is not what lock-subtrees writes for {rev[:12]}")
            failed = 1
        else:
            print(f"{name}: locked at {rev[:12]}")
    if failed:
        print("Run lock-subtrees after the last change, and push the commit it makes.")
    return failed


def is_zero(sha: str) -> bool:
    return set(sha) == {"0"}


def push_refusals(ws: Workspace, lines: list[str]) -> tuple[list[str], bool]:
    """
    Why each pushed update of `main` is refused, and whether a lock is
    stale; an empty list when nothing is refused.
    """
    refused = []
    any_stale = False
    for line in lines:
        fields = line.split()
        if len(fields) != 4 or fields[2] != MAIN:
            continue
        _local_ref, local, _remote_ref, remote = fields
        if is_zero(local):
            refused.append("main: the push deletes it; main is never deleted")
            continue
        if not is_zero(remote):
            if git_ok(ws, "cat-file", "-e", f"{remote}^{{commit}}") is None:
                refused.append(f"main: the remote is at {remote[:12]}, which this repository lacks; fetch, land again")
                continue
            if git_ok(ws, "merge-base", "--is-ancestor", remote, local) is None:
                refused.append(f"main: {local[:12]} is not a descendant of the remote's {remote[:12]}; land again")
                continue
        by_rev: dict[str, list[str]] = {}
        for name in tree_sources(ws, local):
            _text, rev = pinned(ws, name, local)
            if rev is None:
                refused.append(f"{name}: no {LOCK} at {local[:12]}")
                any_stale = True
            else:
                by_rev.setdefault(rev, []).append(name)
        for rev, names in by_rev.items():
            changed = stale(ws, local, rev)
            if changed:
                any_stale = True
                refused.append(
                    f"{', '.join(names)}: locked at {rev[:12]}; {len(changed)} files changed since, first {changed[0]}"
                )
    return refused, any_stale


def pre_push(start: Path, lines: list[str]) -> int:
    refused, any_stale = push_refusals(git_checkout(start), lines)
    if not refused:
        return 0
    print("lock-subtrees: refusing the push of main:", file=sys.stderr)
    print("\n".join(f"  {reason}" for reason in refused), file=sys.stderr)
    if any_stale:
        print(
            "Run `nix run --file . lock-subtrees` after the last change (`pyjj wf land` does it), then push again.",
            file=sys.stderr,
        )
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--check", metavar="REV", nargs="?", const="", help="check the locks at REV (the commit under the working copy)"
    )
    parser.add_argument(
        "--pre-push",
        metavar="REMOTE",
        nargs="*",
        help="git's pre-push hook: remote and URL as arguments, refs on stdin",
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if args.pre_push is not None:
        return pre_push(args.root, sys.stdin.read().splitlines())
    ws = workspace(args.root)
    if args.check is not None:
        return check(ws, resolve(ws, args.check) if args.check else head(ws))
    return write(ws)


if __name__ == "__main__":
    sys.exit(main())
