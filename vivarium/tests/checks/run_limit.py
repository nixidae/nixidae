"""Did each run end at its limit, and say so?

Reads four sandboxed runs' `.attempt`: three that hang, each its own way,
and one that ends in time.

    run_limit LIMIT AWAITS BLOCKS PYTEST ENDS
"""

from __future__ import annotations

import sys
from pathlib import Path

from harness import Evidence, data

GRACE = 60
"""`vivarium.limit.GRACE`."""

SLACK = 60
"""Seconds a loaded host may take to write the verdict and end the guests."""


def finished(run: Evidence) -> dict[str, object]:
    found = [data(event) for event in run.events() if event["kind"] == "run_finished"]
    if len(found) != 1:
        run.fail(f"expected one run_finished event, not {len(found)}")
    return found[0]


def timed_out(name: str, run: Evidence, limit: int, last: int) -> None:
    if run.status() != 8:
        run.fail(f"{name}: status is {run.status()}, not 8")
    verdict = run.phases()
    if verdict["passed"] or not verdict["timed_out"] or f"limit of {limit}s" not in str(verdict["stopped"]):
        run.fail(f"{name}: the verdict does not name the limit")
    if finished(run).get("timed_out") is not True:
        run.fail(f"{name}: run_finished does not say timed_out")
    run.want({"boot": "passed", "hang": "interrupted"})
    total = run.report()["total_seconds"]
    if not limit <= total <= last:
        run.fail(f"{name}: the run took {total:.0f}s, not {limit} to {last}s")
    if not list((run.out / "console").glob("one.log")) or not (run.out / "junit.xml").exists():
        run.fail(f"{name}: no console or no junit.xml: {sorted(path.name for path in run.out.iterdir())}")
    if any((run.out / "access").iterdir()):
        run.fail(f"{name}: access/ is not empty")
    print(f"ok: {name} timed out after {total:.0f}s, with its evidence")


def main() -> None:
    limit = int(sys.argv[1])
    awaits, blocks, pytest, ends = (Evidence(Path(path)) for path in sys.argv[2:])
    # The report is written again after the teardown, so it has the slack too.
    timed_out("awaits", awaits, limit, limit + SLACK)
    for name, run in (("blocks", blocks), ("pytest", pytest)):
        timed_out(name, run, limit, limit + GRACE + SLACK)
        total = run.report()["total_seconds"]
        # An earlier end means the loop could stop the phase, and nothing here tried the watchdog.
        if total < limit + GRACE - 1:
            run.fail(f"{name}: ended after {total:.0f}s, before the watchdog: the phase did not hang the run")
    if ends.status() != 0 or ends.phases()["timed_out"]:
        ends.fail("ends: a run inside its limit did not pass")
    print("ok: a run inside its limit passes")


if __name__ == "__main__":
    main()
