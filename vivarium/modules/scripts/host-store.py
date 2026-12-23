"""vivarium-host-store DATABASE: check that the host's Nix database is there to read."""

from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":
    database = Path(sys.argv[1])
    if not database.exists():
        sys.exit(
            f"no {database}, so the host's store cannot be the lower layer -- "
            "vivarium.hostStore needs a guest that runs outside a Nix build sandbox"
        )
