"""
Run a source's CI on any commit, and delete the scratch branches it leaves.

    ci run WORKFLOW [--rev REV] [--select NAME ...]
        Push REV (default `@-`) to `ci/<change>-<commit>-<random>`, dispatch
        WORKFLOW there, and forget the bookmark. WORKFLOW is a file in
        .github/workflows, with or without `.yml`. `--select` narrows the run
        to groups or cases (ghanix's dynamicMatrix); a workflow without that
        input refuses it. The run deletes its branch when it ends.
    ci sweep [--older-than HOURS] [--dry-run]
        Delete each `ci/` branch whose runs all ended more than HOURS ago
        (default 24): a run that never reached its delete job leaves one.

Run `ci run` in a jj workspace; it calls `pyjj` and `jj` from PATH. `gh` reads
its own login, or GH_TOKEN. stdout is one JSON document; stderr carries what
failed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import yaml

PREFIX: Final = "ci/"
REMOTE: Final = "origin"
WORKFLOWS: Final = Path(".github/workflows")
RUN_URL: Final = re.compile(r"https://\S+/actions/runs/(\d+)")


@dataclass(frozen=True, slots=True)
class Dispatched:
    workflow: str
    branch: str
    commit: str
    select: str | None
    run_id: int
    url: str


@dataclass(frozen=True, slots=True)
class Swept:
    deleted: list[str]
    kept: list[str]


def run(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"ci: {' '.join(args)} failed with exit {done.returncode}:\n{done.stderr.strip()}")
    return done.stdout.strip()


def repo() -> str:
    return os.environ.get("GITHUB_REPOSITORY", "nixidae/nixidae")


# One element per page. Any: GitHub's REST shapes, read field by field.
def gh_pages(path: str) -> list[Any]:
    return json.loads(run("gh", "api", "--paginate", "--slurp", path))


def dispatch_inputs(file: Path) -> dict[str, object]:
    document = yaml.safe_load(file.read_text())
    # YAML 1.1 reads the bare key `on` as the boolean true.
    on = document.get("on", document.get(True)) or {}
    return (on.get("workflow_dispatch") or {}).get("inputs") or {}


def delete_branch(branch: str) -> None:
    """Delete *branch*, or find it gone: its run can end, and delete it, at any moment."""
    args = ["gh", "api", "--method", "DELETE", f"repos/{repo()}/git/refs/heads/{branch}"]
    done = subprocess.run(args, capture_output=True, text=True)
    if done.returncode == 0:
        return
    left = [ref["ref"] for page in gh_pages(f"repos/{repo()}/git/matching-refs/heads/{branch}") for ref in page]
    if f"refs/heads/{branch}" in left:
        raise SystemExit(f"ci: {' '.join(args)} failed with exit {done.returncode}:\n{done.stderr.strip()}")


def ci_run(workflow: str, rev: str, select: list[str]) -> Dispatched:
    root = Path(run("pyjj", "root"))
    name = workflow.removesuffix(".yml")
    file = root / WORKFLOWS / f"{name}.yml"
    if not file.is_file():
        raise SystemExit(f"ci: no workflow {file}")
    selection = ",".join(select) or None
    if selection and "select" not in dispatch_inputs(file):
        raise SystemExit(f"ci: {name} declares no `select` input; run it without --select")

    ids = run("pyjj", "--no-pager", "log", "-r", rev, "--no-graph", "-T", "{{ change_id_short }} {{ commit_id }}", cwd=root)
    change, commit = ids.split()
    # The first run to end deletes its branch, so two runs of one commit must not share it.
    branch = f"{PREFIX}{change}-{commit[:8]}-{secrets.token_hex(2)}"

    run("pyjj", "git", "push", "--remote", REMOTE, "--named", f"{branch}={commit}", cwd=root)
    try:
        args = ["gh", "workflow", "run", file.name, "--repo", repo(), "--ref", branch]
        if selection:
            args += ["-f", f"select={selection}"]
        done = subprocess.run(args, capture_output=True, text=True)
        found = RUN_URL.search(done.stdout + done.stderr)
        said = (done.stdout + done.stderr).strip()
        if done.returncode != 0:
            # No run started, so no delete job will remove the branch.
            delete_branch(branch)
            raise SystemExit(f"ci: dispatch of {file.name} on {branch} failed:\n{said}")
        if found is None:
            # The run has started and needs the branch.
            raise SystemExit(f"ci: {file.name} runs on {branch}, and gh named no run:\n{said}")
    finally:
        # A fetch that sees the run delete a tracked branch abandons its
        # commit, so the bookmark goes now. `pyjj bookmark forget` misses a
        # remote-only bookmark (Lillecarl/pyjj#49).
        run("jj", "--no-pager", "bookmark", "forget", "--include-remotes", branch, cwd=root)
    return Dispatched(
        workflow=file.name,
        branch=branch,
        commit=commit,
        select=selection,
        run_id=int(found.group(1)),
        url=found.group(0),
    )


def last_activity(branch: str, sha: str) -> datetime | None:
    """When the branch last saw a run end; None while a run is still going."""
    pages = gh_pages(f"repos/{repo()}/actions/runs?branch={branch}&per_page=100")
    runs = [r for page in pages for r in page["workflow_runs"]]
    if any(r["status"] != "completed" for r in runs):
        return None
    if runs:
        return max(datetime.fromisoformat(r["updated_at"]) for r in runs)
    # A ref carries no creation time. A branch pushed seconds before its
    # dispatch has no run yet, and an old commit reads as old here; the sweep
    # runs once a day, so that window is small.
    commit = gh_pages(f"repos/{repo()}/commits/{sha}")
    return datetime.fromisoformat(commit[0]["commit"]["committer"]["date"])


def ci_sweep(older_than: timedelta, dry_run: bool) -> Swept:
    refs = [ref for page in gh_pages(f"repos/{repo()}/git/matching-refs/heads/{PREFIX}") for ref in page]
    cutoff = datetime.now(UTC) - older_than
    deleted: list[str] = []
    kept: list[str] = []
    for ref in refs:
        branch = ref["ref"].removeprefix("refs/heads/")
        seen = last_activity(branch, ref["object"]["sha"])
        if seen is None or seen > cutoff:
            kept.append(branch)
            continue
        if not dry_run:
            delete_branch(branch)
        deleted.append(branch)
    return Swept(deleted=deleted, kept=kept)


def main() -> None:
    parser = argparse.ArgumentParser(prog="ci", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="test one commit on a runner")
    run_p.add_argument("workflow")
    run_p.add_argument("--rev", default="@-")
    run_p.add_argument("--select", action="append", default=[], help="a group or case; repeatable")
    sweep_p = sub.add_parser("sweep", help="delete stale ci/ branches")
    sweep_p.add_argument("--older-than", type=float, default=24.0, metavar="HOURS")
    sweep_p.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.command == "run":
        result: Dispatched | Swept = ci_run(args.workflow, args.rev, args.select)
    else:
        result = ci_sweep(timedelta(hours=args.older_than), args.dry_run)
    json.dump(asdict(result), sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
