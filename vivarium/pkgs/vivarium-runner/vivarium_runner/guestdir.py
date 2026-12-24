"""Host access to a directory that a guest writes too, such as its ``/artifacts``.

The guest can replace any name below the directory at any time, with a symlink
to a host file or with a FIFO that blocks its opener. So a path below it is
opened one component at a time, none of them through a symlink, and only a
regular file is read or written.
"""

from __future__ import annotations

import errno
import os
import stat
from contextlib import suppress
from pathlib import Path, PurePath


class GuestPathError(Exception):
    """A name below a guest's directory is not the plain file or directory the host expects."""


def open_directory(base: Path, name: str | PurePath, *, create: bool) -> int:
    """A descriptor of the directory *name* below *base*, which the host trusts. *create* makes what is missing.

    Raises :class:`GuestPathError` for a symlink or anything but a directory.
    """
    parts = PurePath(name).parts
    if PurePath(name).is_absolute() or ".." in parts:
        raise GuestPathError(f"{name} is not a path below {base}")
    directory = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in parts:
            if create:
                with suppress(FileExistsError):
                    os.mkdir(part, 0o755, dir_fd=directory)
            below = _open(part, os.O_RDONLY | os.O_DIRECTORY, 0, directory, base / name)
            os.close(directory)
            directory = below
    except BaseException:
        os.close(directory)
        raise
    return directory


def open_file(base: Path, name: str | PurePath, flags: int, mode: int = 0o644) -> int:
    """A descriptor of the regular file *name* below *base*. ``os.O_CREAT`` in *flags* makes the parents too.

    Raises :class:`GuestPathError` for a symlink or anything but a regular file.
    """
    path = PurePath(name)
    directory = open_directory(base, path.parent, create=bool(flags & os.O_CREAT))
    try:
        # Truncated only once it is known to be a regular file. O_NONBLOCK: a FIFO with no peer blocks its opener.
        fd = _open(path.name, (flags & ~os.O_TRUNC) | os.O_NONBLOCK, mode, directory, base / path)
    finally:
        os.close(directory)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise GuestPathError(f"{base / path} is not a regular file")
        if flags & os.O_TRUNC:
            os.ftruncate(fd, 0)
        os.set_blocking(fd, True)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _open(part: str, flags: int, mode: int, directory: int, whole: Path) -> int:
    try:
        return os.open(part, flags | os.O_NOFOLLOW | os.O_CLOEXEC, mode, dir_fd=directory)
    except OSError as error:
        # ELOOP: a symlink. ENOTDIR: a symlink where a directory belongs. ENXIO: a FIFO nobody reads.
        # EISDIR: a directory where a file belongs.
        if error.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENXIO, errno.EISDIR):
            raise GuestPathError(f"{whole}: {part or '.'} is a symlink or no plain file: {error.strerror}") from error
        raise


def write_file(base: Path, name: str | PurePath, data: bytes) -> Path:
    """Write *data* as the file *name* below *base*, and return its path."""
    with os.fdopen(open_file(base, name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC), "wb") as out:
        out.write(data)
    return base / name


def read_file(base: Path, name: str | PurePath) -> bytes | None:
    """The content of the file *name* below *base*, or ``None`` when there is none."""
    try:
        fd = open_file(base, name, os.O_RDONLY)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as file:
        return file.read()
