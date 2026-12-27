# Use it from Python

A bot can read the files with the classes that wrote them, and check them on the way:

```python
from pathlib import Path

from pynix_review.bundle import Bundle
from pynix_review.plan import plan

bundle = Bundle.model_validate_json(Path("review/bundle/bundle.json").read_text())

for derivation in bundle.derivations:
    print(derivation.depth, derivation.pname, derivation.attrs)
```

`time` of a derivation is `None` when nothing recorded how long it takes. `time.estimate` is
the number of seconds to use, and `time.source` says where it came from. `plan` counts a
derivation without a time as 60 seconds, or as `untimed_seconds`.

## Choose what to build

`plan` is a function with no effects. It takes the cheapest derivations at each depth, until
the seconds are used:

```python
chosen = plan(bundle, budget=1200)

print(chosen.estimate, "seconds for", len(chosen.builds), "derivations")
print(chosen.installables)
```

`installables` holds `/nix/store/....drv^*` for each of them, as `nix build` takes it.
`skipped` holds the rest. The `.drv` files must be in the store: `pr` puts them there, and
`diff` does with `--after-store daemon`. To build them, give the list to `nix build`, or let
`pynix-review build` do it: it plans for itself, and writes a result for each derivation.

## Read the result of a build

`Report` in `pynix_review.build` is `built.json`:

```python
from pynix_review.build import Report

report = Report.model_validate_json(Path("review/built/built.json").read_text())
failed = [result.drv for result in report.results if not result.ok]
```
