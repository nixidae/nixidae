"""
Move nixidae's moving pins, test them, and land them on main when no test regresses.

    pins bump [--branch B] [--no-push]
        `nix flake update` the moving pins on the commit checked out, keep
        each one that would go back, move
        the VyOS release when it is 14 days old (vyos.py) and the CI actions, commit them, lock the
        sources, force-push the result to B and dispatch every daily workflow
        on B.
    pins land [--branch B] [--dry-run]
        When every daily workflow that passes on main also passed on B's
        head, set main's pins and CI actions to B's, lock the sources,
        push main, and dispatch the workflows a push of main starts: a push
        with the run's own token starts none.
    pins actions [--dry-run]
        Move the CI actions in this checkout, and commit nothing. actions.py
        says which release each one takes.

GitHub refuses a workflow file from the run's own token, so `bump` moves the
actions only when PINS_TOKEN holds one with Contents and Workflows for this
repository. Without it, `bump` names the actions that wait.

A git checkout, as CI's: lock-subtrees commits with git there. `gh` reads
GH_TOKEN. stdout is one JSON document; stderr carries what failed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

import vyos
from actions import Commit, Move, Pin, Release, message, moves, pins, read_message, rewrite

if TYPE_CHECKING:
    from collections.abc import Iterable

MOVING: Final = ("nixpkgs", "nix-master")
BRANCH: Final = "pins/daily"
LOCK: Final = "flake.lock"
# What a push of main starts, dispatched by hand after the bot's push.
ON_PUSH: Final = ("josh-export.yml", "checks.yml")
WORKFLOWS: Final = ".github/workflows"
GENERATED: Final = "# GENERATED FILE"
TOKEN: Final = "PINS_TOKEN"
# In a daily workflow, in a job that runs for a release tag only: no daily run tests it.
SKIPPED: Final = frozenset({"softprops/action-gh-release"})
# The `run-name` mark of a run that a dispatch input narrows (`narrowing` in nix/ci.nix).
NARROWED: Final = "[select: "
# In GitHub's annotation of a job that reached `timeout-minutes`.
TIME_LIMIT: Final = "has exceeded the maximum execution time"

# A flake.lock document; its shape is nix's.
type Lock = dict[str, Any]


class Verdict(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    WAITING = "waiting"


@dataclass(frozen=True, slots=True)
class Run:
    workflow: str
    status: str
    conclusion: str | None
    url: str | None


class History(Protocol):
    def holds(self, repo: str, sha: str, older: str) -> bool: ...


class GitHub:
    """The forge of `actions.py`, through `gh`."""

    def __init__(self) -> None:
        self._releases: dict[str, list[Release]] = {}

    def releases(self, repo: str) -> list[Release]:
        if repo not in self._releases:
            said = json.loads(run("gh", "api", f"repos/{repo}/releases?per_page=100"))
            self._releases[repo] = [
                Release(
                    tag=r["tag_name"],
                    published=datetime.fromisoformat(r["published_at"]) if r["published_at"] else None,
                    prerelease=r["prerelease"],
                    draft=r["draft"],
                )
                for r in said
            ]
        return self._releases[repo]

    def tagged(self, repo: str, tag: str) -> Commit:
        said = json.loads(run("gh", "api", f"repos/{repo}/commits/refs/tags/{tag}"))
        return Commit(said["sha"], datetime.fromisoformat(said["commit"]["committer"]["date"]))

    def holds(self, repo: str, sha: str, older: str) -> bool:
        said = json.loads(run("gh", "api", f"repos/{repo}/compare/{sha}...{older}?per_page=1"))
        return said["status"] in ("behind", "identical")


def run(*args: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env and {**os.environ, **env})
    if done.returncode != 0:
        raise SystemExit(f"pins: {' '.join(args)} failed with exit {done.returncode}:\n{done.stderr.strip()}")
    return done.stdout.strip()


def git(root: Path, *args: str) -> str:
    return run("git", "-C", str(root), *args)


def repo() -> str:
    return os.environ.get("GITHUB_REPOSITORY", "nixidae/nixidae")


def revs(lock: Lock) -> dict[str, str]:
    return {name: lock["nodes"][name]["locked"]["rev"] for name in MOVING}


def backwards(history: History, held: Lock, moved: Lock) -> list[str]:
    """The pins of *moved* that are older than those of *held*. A channel can stand behind a pin set by hand."""
    old, new = revs(held), revs(moved)
    return [
        name
        for name in MOVING
        if old[name] != new[name]
        and history.holds("{owner}/{repo}".format_map(held["nodes"][name]["locked"]), old[name], new[name])
    ]


def lock_at(root: Path, rev: str) -> Lock:
    return json.loads(git(root, "show", f"{rev}:{LOCK}"))


def render(lock: Lock) -> str:
    # The layout nix writes, as lock-subtrees renders it.
    return json.dumps(lock, indent=2, sort_keys=True) + "\n"


def daily(root: Path) -> list[str]:
    return json.loads(run("nix", "eval", "--json", "--file", str(root), "ciDailyWorkflows"))


def dispatch(workflows: list[str] | tuple[str, ...], ref: str) -> None:
    for workflow in workflows:
        run("gh", "workflow", "run", workflow, "--repo", repo(), "--ref", ref)


def push(root: Path, *args: str, token: str | None) -> None:
    """`git push`, as the owner of *token* when there is one.

    `actions/checkout` keeps the run's own token as a header in the git
    configuration, and a header wins over a URL. The empty value clears it.
    """
    env = None
    if token is not None:
        header = "http.https://github.com/.extraheader"
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env = {
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": header,
            "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": header,
            "GIT_CONFIG_VALUE_1": f"AUTHORIZATION: basic {basic}",
        }
    run("git", "-C", str(root), "push", "--quiet", *args, env=env)


def sources(root: Path) -> list[Path]:
    """The files that name an action by hand; the other workflows render from them."""
    listed = git(root, "ls-files", "--", "*.nix", f"{WORKFLOWS}/*.yml").splitlines()
    return [p for p in map(root.joinpath, listed) if p.is_file() and not p.read_text().startswith(GENERATED)]


def due(root: Path, workflows: list[str]) -> list[Move]:
    """Where the actions of this checkout go. *workflows* are the daily ones, which test them."""
    found: set[Pin] = set().union(*(pins(p.read_text()) for p in sources(root)))
    ran = set().union(*(pins((root / WORKFLOWS / w).read_text()) for w in workflows))
    return moves(found, {(p.action, p.sha) for p in ran if p.action not in SKIPPED}, GitHub(), datetime.now(UTC))


def apply(root: Path, made: list[Move]) -> bool:
    """Do *made* in the files, and render the workflows. False when no file names an old commit."""
    changed = False
    for path in sources(root):
        text = path.read_text()
        new = rewrite(text, made)
        if new != text:
            path.write_text(new)
            changed = True
    if changed:
        run("nix", "run", "--file", str(root), "ci-workflow-update", cwd=root)
    return changed


def commit_actions(root: Path, made: list[Move]) -> bool:
    if not made or not apply(root, made):
        return False
    git(root, "commit", "--quiet", "--all", "-m", message(made))
    return True


def actions(root: Path, *, dry_run: bool) -> int:
    made = due(root, daily(root))
    if made and not dry_run:
        apply(root, made)
    print(json.dumps({"moves": [asdict(m) for m in made], "applied": bool(made) and not dry_run}))
    return 0


def commit(root: Path, before: dict[str, str], after: dict[str, str]) -> None:
    moved = "\n".join(f"- {name}: {before[name][:12]} to {after[name][:12]}" for name in MOVING if before[name] != after[name])
    text = f"Move the nixpkgs and Nix master pins\n\n{moved}\n\nWritten by pins."
    git(root, "commit", "--quiet", "-m", text, "--", LOCK)


def vyos_at(root: Path, rev: str) -> dict[str, str] | None:
    """The VyOS pin of *rev*, or None before the pin existed."""
    if not git(root, "ls-tree", "--name-only", rev, "--", vyos.FILE):
        return None
    return json.loads(git(root, "show", f"{rev}:{vyos.FILE}"))


def vyos_newest(held: dict[str, str]) -> dict[str, str]:
    found = vyos.newest(json.loads(run("gh", "api", f"repos/{vyos.REPO}/releases?per_page=30")))
    if found is None:
        print("::warning::no VyOS release carries an ISO with a digest; the pin stays", file=sys.stderr)
    return found or held


def commit_vyos(root: Path, before: dict[str, str], after: dict[str, str]) -> bool:
    if before == after:
        return False
    (root / vyos.FILE).write_text(vyos.render(after))
    git(root, "commit", "--quiet", "-m", vyos.message(before, after), "--", vyos.FILE)
    return True


def lock_sources(root: Path) -> None:
    run("lock-subtrees", "--root", str(root))


def bump(root: Path, branch: str, *, publish: bool, token: str | None) -> int:
    if git(root, "status", "--porcelain"):
        raise SystemExit("pins: the checkout has uncommitted changes")
    # Read on the pins main holds: the moved ones may not evaluate, and then
    # no test runs and `land` would wait for runs that never start.
    workflows = daily(root)
    made = due(root, workflows)
    # A local run has no use for the token.
    may = token is not None or not publish
    # Before the pins move: rendering needs a nixpkgs that evaluates.
    acted = may and commit_actions(root, made)
    if made and not may:
        print(f"::warning::{len(made)} CI actions wait for {TOKEN}, or for `pins actions` by hand", file=sys.stderr)
    held_lock: Lock = json.loads((root / LOCK).read_text())
    run("nix", "flake", "update", *MOVING, "--flake", str(root))
    moved: Lock = json.loads((root / LOCK).read_text())
    if kept := backwards(GitHub(), held_lock, moved):
        for name in kept:
            moved["nodes"][name] = held_lock["nodes"][name]
        (root / LOCK).write_text(render(moved))
    before, after = revs(held_lock), revs(moved)
    if before != after:
        commit(root, before, after)
    held = json.loads((root / vyos.FILE).read_text())
    released = vyos_newest(held) if vyos.due(held, datetime.now(UTC).date()) else held
    bumped = commit_vyos(root, held, released) or before != after or acted
    result: dict[str, Any] = {
        "bumped": bumped,
        "before": before,
        "after": after,
        "kept": kept,
        "vyos": {"before": held["version"], "after": released["version"]},
        "actions": [asdict(m) for m in made],
        "actions_moved": acted,
        "workflows": workflows,
    }
    if bumped:
        lock_sources(root)
        result["commit"] = git(root, "rev-parse", "HEAD")
        if publish:
            push(root, "--force", "origin", f"HEAD:refs/heads/{branch}", token=token if acted else None)
            dispatch(workflows, branch)
            result["dispatched"] = True
    print(json.dumps(result))
    return 0


def full_runs(workflow: str, *filters: str) -> list[dict[str, Any]]:
    """The newest runs of the whole *workflow*, newest first, in the shape of GitHub's API."""
    out = run(
        "gh", "api", "--method", "GET", f"repos/{repo()}/actions/workflows/{workflow}/runs",
        *filters, "-f", "per_page=20",
    )
    # A dispatch can run a part of the workflow, and the name says so.
    # Its verdict is not the workflow's.
    return [r for r in json.loads(out)["workflow_runs"] if NARROWED not in r["display_title"]]


def newest(workflow: str, runs: Iterable[dict[str, Any]]) -> Run:
    for found in runs:
        return Run(workflow, found["status"], found["conclusion"], found["html_url"])
    return Run(workflow, "missing", None, None)


def latest_run(workflow: str, sha: str) -> Run:
    return newest(workflow, full_runs(workflow, "-f", f"head_sha={sha}", "-f", "event=workflow_dispatch"))


def has_result(found: dict[str, Any]) -> bool:
    """
    Does this completed run say if the workflow passes?

    A newer run or a person cancels a run, and then it says nothing. GitHub
    also calls a run "cancelled" when a job reaches its time limit. That is
    a failure, and only the job's annotation tells the two apart.
    """
    if found["conclusion"] != "cancelled":
        return True
    # `--slurp` gives one list of pages.
    pages = json.loads(run("gh", "api", "--paginate", "--slurp", f"repos/{repo()}/actions/runs/{found['id']}/jobs?per_page=100"))
    jobs = [job for page in pages for job in page["jobs"]]
    if any(job["conclusion"] in ("failure", "timed_out") for job in jobs):
        return True
    return any(
        TIME_LIMIT in (note["message"] or "")
        for job in jobs
        if job["conclusion"] == "cancelled"
        for note in json.loads(run("gh", "api", f"repos/{repo()}/check-runs/{job['id']}/annotations"))
    )


def baseline(workflow: str) -> Run:
    return newest(workflow, filter(has_result, full_runs(workflow, "-f", "branch=main", "-f", "status=completed")))


def regressed(tested: Run, base: Run) -> bool:
    # A workflow with no completed run on main counts as green there.
    return tested.conclusion != "success" and base.conclusion in ("success", None)


def verdict(runs: list[Run], baselines: list[Run]) -> Verdict:
    # Not "every run passed": a workflow red on main would hold the pins forever.
    if any(r.status != "completed" for r in runs):
        return Verdict.WAITING
    if any(regressed(r, b) for r, b in zip(runs, baselines, strict=True)):
        return Verdict.FAILED
    return Verdict.PASSED


def moved_on(root: Path, head: str) -> list[Move]:
    """The actions that the bump at *head* moved."""
    return read_message(git(root, "log", "--format=%B", f"origin/main..{head}"))


def names(root: Path, rev: str, move: Move) -> bool:
    """Does *rev* still have the old commit? A person may have moved it on main."""
    found = subprocess.run(
        ["git", "-C", str(root), "grep", "--quiet", "--fixed-strings", f"{move.action}@{move.old}", rev, "--", "*.nix", WORKFLOWS],
    )
    if found.returncode > 1:
        raise SystemExit(f"pins: git grep failed with exit {found.returncode}")
    return found.returncode == 0


def land(root: Path, branch: str, *, dry_run: bool, token: str | None) -> int:
    if not git(root, "ls-remote", "--heads", "origin", branch):
        print(json.dumps({"landed": False, "reason": f"no branch {branch}: no bump has run"}))
        return 0
    git(root, "fetch", "--quiet", "origin", "main", branch)
    head = git(root, "rev-parse", f"origin/{branch}")
    tested = lock_at(root, head)
    main = lock_at(root, "origin/main")
    made = [m for m in moved_on(root, head) if names(root, "origin/main", m)]
    held = vyos_at(root, "origin/main")
    if held is None:
        raise SystemExit(f"pins: main holds no {vyos.FILE}")
    released = vyos_at(root, head) or held
    result: dict[str, Any] = {
        "head": head,
        "tested": revs(tested),
        "main": revs(main),
        "vyos": {"tested": released["version"], "main": held["version"]},
        "actions": [asdict(m) for m in made],
    }
    if revs(main) == revs(tested) and released == held and not made:
        result["landed"] = False
        result["reason"] = "main holds these pins"
        print(json.dumps(result))
        return 0
    if older := backwards(GitHub(), main, tested):
        result["landed"] = False
        result["reason"] = f"main holds newer pins: {', '.join(older)}"
        print(json.dumps(result))
        return 0
    workflows = daily(root)
    runs = [latest_run(w, head) for w in workflows]
    baselines = [baseline(w) for w in workflows]
    state = verdict(runs, baselines)
    result["verdict"] = state
    result["regressions"] = [asdict(r) for r, b in zip(runs, baselines, strict=True) if regressed(r, b)]
    result["red_on_main"] = [asdict(b) for b in baselines if b.conclusion not in ("success", None)]
    # A failed verdict exits 0: its runs on the branch are red already, and
    # this job runs every three hours until the next bump.
    if state is not Verdict.PASSED or dry_run:
        result["landed"] = False
        print(json.dumps(result))
        return 0
    before = revs(main)
    git(root, "checkout", "--quiet", "--detach", "origin/main")
    acted = commit_actions(root, made)
    if before != revs(tested):
        for name in MOVING:
            main["nodes"][name] = tested["nodes"][name]
        (root / LOCK).write_text(render(main))
        commit(root, before, revs(tested))
    commit_vyos(root, held, released)
    lock_sources(root)
    owner = token if acted else None
    push(root, "origin", "HEAD:refs/heads/main", token=owner)
    if owner is None:
        dispatch(ON_PUSH, "main")
    result["landed"] = True
    result["commit"] = git(root, "rev-parse", "HEAD")
    print(json.dumps(result))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    bump_parser = commands.add_parser("bump")
    bump_parser.add_argument("--branch", default=BRANCH)
    bump_parser.add_argument("--no-push", action="store_true")
    land_parser = commands.add_parser("land")
    land_parser.add_argument("--branch", default=BRANCH)
    land_parser.add_argument("--dry-run", action="store_true")
    actions_parser = commands.add_parser("actions")
    actions_parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = Path(git(args.root, "rev-parse", "--show-toplevel"))
    if args.command == "actions":
        return actions(root, dry_run=args.dry_run)
    # An unset secret reads as an empty string.
    token = os.environ.get(TOKEN) or None
    if args.command == "bump":
        return bump(root, args.branch, publish=not args.no_push, token=token)
    return land(root, args.branch, dry_run=args.dry_run, token=token)


if __name__ == "__main__":
    sys.exit(main())
