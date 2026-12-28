"""Are the last lines of each guest's unit on the host?

last_words ATTEMPT GUEST...
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from harness import Evidence, data

LINES = [f"last-{number}" for number in range(50)]


def main() -> None:
    run = Evidence(Path(sys.argv[1]))
    if run.status() != 0:
        run.fail(f"the run did not pass: {run.status()}")
    lost: list[str] = []
    for guest in sys.argv[2:]:
        stream = run.out / "artifacts" / guest / "journal.jsonl"
        for number, line in enumerate(stream.read_text().splitlines()):
            try:
                json.loads(line)
            except json.JSONDecodeError as error:
                run.fail(f"{guest}: line {number} of {stream} is no entry: {error}: {line[:80]!r}")
        journal = [e for e in run.events() if e["kind"] == "journal" and e.get("machine") == guest]
        found = [e.get("text") for e in journal if data(e).get("unit") == "last-words.service"]
        said = [text for text in found if text in LINES]
        print(f"{guest}: {len(said)} of {len(LINES)} lines")
        if said != LINES:
            lost.append(guest)
    if lost:
        run.fail(f"the last lines are not all there, once and in order: {lost}")
    print("ok: every guest's last lines are on the host")


if __name__ == "__main__":
    main()
