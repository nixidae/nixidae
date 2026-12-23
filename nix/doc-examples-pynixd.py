"""Load the settings of each pynixd guide as pynixd does, and refuse a key that pynixd would ignore.

The NixOS module takes any JSON, so an evaluated guide proves nothing about its settings.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

from pynixd.config import PynixdSettings

if TYPE_CHECKING:
    from collections.abc import Iterator


def ignored(given: object, model: object, path: str) -> Iterator[str]:
    """Each key of *given* that *model*, which pynixd made of it, does not have."""
    if not isinstance(given, dict):
        return
    for key, value in given.items():
        name = f"{path}.{key}"
        if isinstance(model, BaseModel):
            if key not in type(model).model_fields:
                yield name
            else:
                yield from ignored(value, getattr(model, key), name)
        elif isinstance(model, dict):
            yield from ignored(value, model.get(key), name)


def main() -> None:
    guides: dict[str, str] = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    for guide, config in guides.items():
        os.environ["PYNIXD_CONFIG"] = config
        settings = PynixdSettings()
        if unknown := list(ignored(json.loads(Path(config).read_text(encoding="utf-8")), settings, "settings")):
            raise SystemExit(f"{guide}: pynixd ignores {', '.join(unknown)}")
        print(f"{guide}: {', '.join(sorted(settings.stores)) or 'no store'}")


main()
