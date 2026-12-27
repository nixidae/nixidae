"""Render a workflow's JSON as YAML, with a literal block for every multi-line string.

`evalWorkflow` returns a value and writing it is the caller's job, because the
callers disagree about the gate and about the formatter. They do not disagree
about the writer.

A caller reaches it as `ghalib.toYamlScript`, which is a path and not a store
path, so ghanix still needs `lib` and nothing else:

    python3 ${ghalib.toYamlScript} "$valuePath" > out.yaml

`pkgs.formats.yaml` is remarshal, which writes a multi-line string as one
escaped double-quoted scalar. A `run:` body holding a ten-line shell script
then arrives as a single 600-column line with `\n` in it, which nobody reads
and no reviewer can diff.

A step that several jobs share is written once, with an anchor, and each later
job has an alias to it. GitHub refuses a file over 512,000 bytes with a run that
has no job and no message, and 70 jobs that each install Nix pass that.

PyYAML's resolvers are YAML 1.1's, which is what quotes the `on:` key. A
workflow needs that: to a 1.1 parser an unquoted `on` is the boolean `true`.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

import yaml


class BlockDumper(yaml.SafeDumper):
    """A dumper with literal blocks for strings, and an anchor named after its step."""

    def generate_anchor(self, node: yaml.Node) -> str:
        """The step's name or action in lower case, with a number where two steps share it."""
        fields = {key.value: value.value for key, value in node.value}
        label = str(fields.get("name") or fields.get("uses") or "step").partition("@")[0]
        anchor = base = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40].strip("-") or "step"
        count = 1
        while anchor in self.anchors.values():
            count += 1
            anchor = f"{base}-{count}"
        return anchor


def _represent_str(dumper: yaml.SafeDumper, data: str) -> yaml.Node:
    # PyYAML falls back to a quoted scalar on its own where a literal block
    # cannot hold the string -- a line ending in whitespace, for one.
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


BlockDumper.add_representer(str, _represent_str)


def share_steps(workflow: dict[str, Any]) -> dict[str, Any]:  # GitHub's schema, passed through
    """*workflow* with one object for all equal steps, which PyYAML writes as an anchor and aliases."""
    seen: dict[str, dict[str, Any]] = {}
    jobs = {
        name: job
        | (
            {"steps": [seen.setdefault(json.dumps(step, sort_keys=True), step) for step in job["steps"]]}
            if "steps" in job
            else {}
        )
        for name, job in workflow.get("jobs", {}).items()
    }
    return workflow | ({"jobs": jobs} if jobs else {})


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as handle:
        value = share_steps(json.load(handle))
    sys.stdout.write(
        yaml.dump(
            value,
            Dumper=BlockDumper,
            allow_unicode=True,
            default_flow_style=False,
            sort_keys=True,
            # No wrapping. A substituter list is one long value, and a line
            # broken in the middle of it is harder to read than a long one.
            width=10**6,
        )
    )


if __name__ == "__main__":
    main()
