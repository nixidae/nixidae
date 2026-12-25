"""The guest's files, for the host: whole contents in one call, no shell between.

A command would put a file's contents on a command line, where the run's
events record them and a shell reads its quotes.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Final

import psutil

from .channel import FileInfo, FileKind, MountInfo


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


_KINDS: Final = {
    stat.S_IFREG: FileKind.FILE,
    stat.S_IFDIR: FileKind.DIRECTORY,
    stat.S_IFLNK: FileKind.SYMLINK,
    stat.S_IFSOCK: FileKind.SOCKET,
    stat.S_IFIFO: FileKind.FIFO,
    stat.S_IFBLK: FileKind.BLOCK,
    stat.S_IFCHR: FileKind.CHARACTER,
}


def info(path: Path, *, follow: bool) -> FileInfo:
    """What `stat` says of *path*, or of the symlink itself without *follow*."""
    found = path.stat(follow_symlinks=follow)
    return {
        "kind": _KINDS[stat.S_IFMT(found.st_mode)],
        "size": found.st_size,
        "mode": stat.S_IMODE(found.st_mode),
        "uid": found.st_uid,
        "gid": found.st_gid,
        "inode": found.st_ino,
        "mtime": found.st_mtime,
    }


def append(path: Path, data: bytes) -> None:
    """Add *data* at the end of *path*, which it creates when missing."""
    with path.open("ab") as file:
        file.write(data)


def make_directory(path: Path, mode: int) -> None:
    """Make *path* a directory, with each missing one above it. One that is there keeps its mode."""
    make_parents(path / "in", mode)
    if not path.is_dir():
        raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(path))


def remove(path: Path, *, recursive: bool) -> None:
    """Remove *path*: a symlink itself, never what it names. One that is not there is no error."""
    if path.is_dir() and not path.is_symlink():
        if recursive:
            shutil.rmtree(path)
        else:
            path.rmdir()
        return
    path.unlink(missing_ok=True)


def mounts() -> tuple[MountInfo, ...]:
    """Every mount the agent sees, in the order the kernel lists them."""
    return tuple(
        {"path": one.mountpoint, "device": one.device, "filesystem": one.fstype, "options": tuple(one.opts.split(","))}
        for one in psutil.disk_partitions(all=True)
    )
