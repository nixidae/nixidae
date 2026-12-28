"""What Nix hands the runner, as a validated model.

A free-form dict is what the old spec was, and every field it carried had
to be read defensively at the point of use.  A model says the shape once,
rejects a malformed spec with the field named, and gives a type checker
something to check a caller against.

Nothing here decides anything.  The spec is **input**: the runner and the
recipes are built once and do not move when it does, so a value in here
never reaches an image, a database or a derivation the guests depend on.
See `docs/design/history/running-anywhere.md`, area 0a.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from vivarium_runner.machine_spec import MachineSpecJson


class SpecError(ValueError):
    """The spec cannot be run by this runner."""


class Strict(BaseModel):
    """A field this runner does not know is an error, not something to drop.

    Measured on nixkube: a spec from a newer `lib.nix` carried
    `pythonPath`, an older runner ignored the field, and a phase then
    failed on an import that the field existed to make work. Nothing
    said the two were out of step.
    """

    model_config = ConfigDict(extra="forbid")


class PytestSpec(Strict):
    """A pytest run as a phase. See `vivarium/pytest_plugin.py`."""

    tests: Path
    """A test file or a directory of them, `conftest.py` included."""

    args: list[str] = Field(default_factory=list)
    """Given to pytest after the runner's own. `-k`, `-x`, `-m`."""


class PhaseSpec(Strict):
    """One unit of work, declared in Nix and ordered there.

    The list arrives sorted: `lib.toposort` runs during evaluation, so a
    cycle is an evaluation error and never reaches this.  `after` is kept
    anyway, because it is what says which phases a failure takes with it.

    Exactly one of `script` and `pytest`. Nix asserts it too; this is
    for a spec that did not come from Nix.
    """

    name: str
    script: Path | None = None
    pytest: PytestSpec | None = None
    after: list[str] = Field(default_factory=list)

    nodes: list[str] = Field(default_factory=list)
    """The guests this phase uses; empty is every guest. Two phases whose
    guests do not overlap run at the same time. See `phases.launchable`."""

    timeout: float | None = None
    """Seconds the phase may run before it fails; none is no limit."""

    nodesFromDependents: bool = False  # noqa: N815 -- Nix writes it, so Nix spells it
    """Its guests are those of the phases after it. See `phases.guests`."""

    @model_validator(mode="after")
    def _one_kind(self) -> PhaseSpec:
        if (self.script is None) == (self.pytest is None):
            raise ValueError(f"phase {self.name} needs exactly one of script and pytest")
        return self

    always: bool = False
    """Run even when something in `after` failed.

    `after` normally means two things at once: run me later, and do not
    bother if that failed. A phase that collects evidence wants only the
    first -- a journal is most wanted on the run where something broke,
    and a journal phase ordered after everything would otherwise be
    skipped by the very failure it exists to explain.

    Nothing is expanded *through* one of these either: a phase after the
    journal is not skipped because a phase before the journal failed.
    """


class Knob(Strict):
    """One declared steer, already resolved.

    Nix resolves it, because Nix is where it can change what is *built* —
    a phase order, a guest's memory, a different image — which no amount
    of reading the environment at run time can do.

    `source` is carried rather than inferred. A knob set to the same text
    as its default would otherwise read as "default", and the whole
    reason this is printed is to make a misspelled variable visible.
    """

    value: str
    source: str
    env: str


class SegmentSpec(Strict):
    """`segments.<name>`, as far as the runner acts on it. Its `mtu` is on
    each interface, where every backend reads it."""

    hub: bool = False
    """Frames pass through the runner's hub even with two members."""

    capture: bool = False
    """The hub writes the segment's frames to `<out>/pcap/<name>.pcap`
    from boot. `mkTest` sets `hub` with it."""

    instanceAddresses: list[str] = Field(default_factory=list)  # noqa: N815 -- Nix writes it, so Nix spells it
    """The first template instance's addresses here; slot n gets each plus n."""


class Spec(Strict):
    """A whole run, as evaluating the module system produced it."""

    vivarium: Path | None = None
    """The `vivarium` package that wrote this spec's library, whose runner is
    the one that knows every field in it. A front door that did not build
    the spec -- `vivarium-mcp` given a spec path -- runs this one rather than
    its own."""

    name: str = "vivarium"
    """What the run is called. Nix knows it, so nothing has to guess it
    from a store path -- a JUnit suite named after a hash is a suite
    whose name changes every time anything changes."""

    machines: list[MachineSpecJson]
    """The runner's own shape, closed: pydantic checks every key and value
    here, so `MachineSpec.from_json` reads a spec it knows. Only
    `launch.config` and `control.config` stay open; the backend and the
    control kind check those."""

    templates: list[MachineSpecJson] = Field(default_factory=list)
    """`templates.<name>`: guests a phase boots with `vms.launch`, in `machines`' shape."""

    instanceBase: int = 0  # noqa: N815 -- Nix writes it, so Nix spells it
    """The first index an instance takes. Nix gives the nodes and the templates theirs below it."""

    segments: dict[str, SegmentSpec] = Field(default_factory=dict)
    phases: list[PhaseSpec] = Field(default_factory=list)
    timeout: float | None = None
    """Seconds the whole run may take, boot included and pauses not; none is no limit."""

    settings: dict[str, Any] = Field(default_factory=dict)
    """A test's own values, as the runner's `Machines.settings` holds them."""

    pythonPath: list[Path] = Field(default_factory=list)  # noqa: N815 -- Nix writes it, so Nix spells it
    """Directories every phase script can import from."""
    trustRoots: list[Path] = Field(default_factory=list)  # noqa: N815 -- Nix writes it, so Nix spells it
    """`trust.roots`: PEM files of CAs the host trusts for this run, beside the lab root."""
    knobs: dict[str, Knob] = Field(default_factory=dict)

    unshare: Path | None = None
    """util-linux's, which puts `vivarium run` in its own namespace. See
    `vivarium/namespace.py`."""

    @classmethod
    def read(cls, path: Path) -> Spec:
        raw = json.loads(path.read_text())
        try:
            return cls.model_validate(raw)
        except ValidationError as error:
            named = raw.get("vivarium") or "(none named)"
            if unknown := _fields(error, "extra_forbidden"):
                raise SpecError(
                    f"the spec has fields this runner does not know: {', '.join(unknown)}."
                    f" A newer vivarium wrote it; run it with the `vivarium` it names, {named}"
                ) from None
            if missing := _fields(error, "missing"):
                raise SpecError(
                    f"the spec lacks fields this runner needs: {', '.join(missing)}."
                    f" An older vivarium wrote it; run it with the `vivarium` it names, {named}"
                ) from None
            raise


def _fields(error: ValidationError, kind: str) -> list[str]:
    """The dotted path of each field *error* reports as *kind*."""
    return [".".join(str(part) for part in item["loc"]) for item in error.errors() if item["type"] == kind]
