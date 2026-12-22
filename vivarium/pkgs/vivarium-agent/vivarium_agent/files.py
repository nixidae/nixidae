"""The guest's files, for the host: whole contents in one call, no shell between.

A command would put a file's contents on a command line, where the run's
events record them and a shell reads its quotes.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def make_parents(path: Path, mode: int) -> None:
    """Create the directories above *path* that are missing, each with *mode*."""
    missing = [parent for parent in path.parents if not parent.exists()]
    for directory in reversed(missing):
        directory.mkdir(exist_ok=True)
        # Not mkdir's own mode: the umask takes bits off that.
        directory.chmod(mode)


def write(path: Path, data: bytes, mode: int, parents: int) -> None:
    """Make *path* hold *data* with *mode*, whole or not at all.

    Written beside *path* and renamed, so a unit that waits for the file
    never reads half of it, and a secret is never readable at another mode.
    """
    make_parents(path, parents)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            os.fchmod(file.fileno(), mode)
        Path(name).replace(path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
