"""
Move nixidae's moving pins, test them, and land them on main when no test regresses.

    pins bump [--branch B] [--no-push]
        `nix flake update` the moving pins on the commit checked out, commit
        the root lock, lock the sources, force-push the result to B and
        dispatch every daily workflow on B.
    pins land [--branch B] [--dry-run]
        When every daily workflow that passes on main also passed on B's
        head, set main's moving pins to B's, lock the sources, push main,
        and dispatch the workflows a push of main starts: a push with the
        run's own token starts none.

A git checkout, as CI's: lock-subtrees commits with git there. `gh` reads
GH_TOKEN. stdout is one JSON document; stderr carries what failed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

MOVING: Final = ("nixpkgs", "nix-master")
BRANCH: Final = "pins/daily"
LOCK: Final = "flake.lock"
# What a push of main starts, dispatched by hand after the bot's push.
ON_PUSH: Final = ("josh-export.yml", "checks.yml")
# The `run-name` mark of a run narrowed by `select` (ghanix/matrix.nix).
NARROWED: Final = "[select: "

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


def run(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"pins: {' '.join(args)} failed with exit {done.returncode}:\n{done.stderr.strip()}")
    return done.stdout.strip()


def git(root: Path, *args: str) -> str:
    return run("git", "-C", str(root), *args)


def repo() -> str:
    return os.environ.get("GITHUB_REPOSITORY", "nixidae/nixidae")


def revs(lock: Lock) -> dict[str, str]:
    return {name: lock["nodes"][name]["locked"]["rev"] for name in MOVING}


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


def commit(root: Path, before: dict[str, str], after: dict[str, str]) -> None:
    moved = "\n".join(f"- {name}: {before[name][:12]} to {after[name][:12]}" for name in MOVING if before[name] != after[name])
    message = f"Move the nixpkgs and Nix master pins\n\n{moved}\n\nWritten by pins."
    git(root, "commit", "--quiet", "-m", message, "--", LOCK)
    run("lock-subtrees", "--root", str(root))


def bump(root: Path, branch: str, *, push: bool) -> int:
    if git(root, "status", "--porcelain"):
        raise SystemExit("pins: the checkout has uncommitted changes")
    # Read on the pins main holds: the moved ones may not evaluate, and then
    # no test runs and `land` would wait for runs that never start.
    workflows = daily(root)
    before = revs(json.loads((root / LOCK).read_text()))
    run("nix", "flake", "update", *MOVING, "--flake", str(root))
    after = revs(json.loads((root / LOCK).read_text()))
    result: dict[str, Any] = {"bumped": before != after, "before": before, "after": after, "workflows": workflows}
    if before != after:
        commit(root, before, after)
        result["commit"] = git(root, "rev-parse", "HEAD")
        if push:
            git(root, "push", "--quiet", "--force", "origin", f"HEAD:refs/heads/{branch}")
            dispatch(workflows, branch)
            result["dispatched"] = True
    print(json.dumps(result))
    return 0


def newest_full_run(workflow: str, *filters: str) -> Run:
    out = run(
        "gh", "api", "--method", "GET", f"repos/{repo()}/actions/workflows/{workflow}/runs",
        *filters, "-f", "per_page=20",
    )
    # A dispatch with `select` runs part of the workflow, and ghanix's
    # `dynamicMatrix` names it so. Its verdict is not the workflow's.
    runs = [r for r in json.loads(out)["workflow_runs"] if NARROWED not in r["display_title"]]
    if not runs:
        return Run(workflow, "missing", None, None)
    newest = runs[0]
    return Run(workflow, newest["status"], newest["conclusion"], newest["html_url"])


def latest_run(workflow: str, sha: str) -> Run:
    return newest_full_run(workflow, "-f", f"head_sha={sha}", "-f", "event=workflow_dispatch")


def baseline(workflow: str) -> Run:
    return newest_full_run(workflow, "-f", "branch=main", "-f", "status=completed")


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


def land(root: Path, branch: str, *, dry_run: bool) -> int:
    if not git(root, "ls-remote", "--heads", "origin", branch):
        print(json.dumps({"landed": False, "reason": f"no branch {branch}: no bump has run"}))
        return 0
    git(root, "fetch", "--quiet", "origin", "main", branch)
    head = git(root, "rev-parse", f"origin/{branch}")
    tested = lock_at(root, head)
    main = lock_at(root, "origin/main")
    result: dict[str, Any] = {"head": head, "tested": revs(tested), "main": revs(main)}
    if revs(main) == revs(tested):
        result["landed"] = False
        result["reason"] = "main holds these pins"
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
    for name in MOVING:
        main["nodes"][name] = tested["nodes"][name]
    (root / LOCK).write_text(render(main))
    commit(root, before, revs(tested))
    git(root, "push", "--quiet", "origin", "HEAD:refs/heads/main")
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
    args = parser.parse_args()
    root = Path(git(args.root, "rev-parse", "--show-toplevel"))
    if args.command == "bump":
        return bump(root, args.branch, push=not args.no_push)
    return land(root, args.branch, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
