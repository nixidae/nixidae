"""vivarium-install-bootloader TOPLEVEL: hand the runner the bootspec to boot after a reboot.

A system with no bootspec, and a guest whose /artifacts is not the host's,
have nothing to hand over.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ARTIFACTS = Path("/artifacts")


def main(argv: list[str]) -> None:
    bootspec = Path(argv[0]) / "boot.json"
    if bootspec.exists() and ARTIFACTS.is_mount():
        target = ARTIFACTS / "bootloader.json"
        shutil.copyfile(bootspec, target)
        # The store's file is read-only, and the next switch writes this one again.
        target.chmod(0o644)


if __name__ == "__main__":
    main(sys.argv[1:])
