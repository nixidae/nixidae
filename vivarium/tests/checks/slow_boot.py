"""Does a boot that takes too long say what it waited for?

Reads the sandboxed run's `.attempt`. The start of the guest's service
UNIT never ends, and `vivarium.startupTimeout` is 5 seconds.

    slow_boot ATTEMPT UNIT
"""

from __future__ import annotations

import sys
from pathlib import Path

from harness import Evidence


def main() -> None:
    out, unit = sys.argv[1:]
    run = Evidence(Path(out))
    run.want({"boot": "failed"})
    [error] = [phase["error"] or "" for phase in run.phases()["phases"] if phase["name"] == "boot"]
    if "within 5s (vivarium.startupTimeout)" not in error:
        run.fail("the error does not name the limit that the guest set")
    _, _, rest = error.partition("still starting:\n")
    starting = rest.partition("\nand these failed:")[0].split()
    if unit not in starting:
        run.fail(f"{unit} still starts, and the error names {starting}")
    if "waits.service" in starting:
        run.fail(f"waits.service only waits its turn, and the error names {starting}")
    print(f"ok: the error names {starting}")


if __name__ == "__main__":
    main()
