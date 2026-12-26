"""The guest's files, for the host: whole contents in one call, no shell between.

A command would put a file's contents on a command line, where the run's
events record them and a shell reads its quotes.
"""

from __future__ import annotations

import contextlib
import errno
import fnmatch
import grp
import os
import pwd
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


def copy(source: Path, target: Path) -> None:
    """Make *target* a copy of *source*, a file or a whole tree, that its owner can write."""
    make_parents(target, 0o755)
    if not source.is_dir():
        shutil.copyfile(source, target)
        target.chmod(stat.S_IMODE(source.stat().st_mode) | stat.S_IWUSR)
        return
    # Not `copy2`: a store path's files are of 1970, which zip and make refuse or misread.
    shutil.copytree(source, target, symlinks=True, copy_function=shutil.copy)
    for path in (target, *target.rglob("*")):
        if not path.is_symlink():
            path.chmod(stat.S_IMODE(path.stat().st_mode) | stat.S_IWUSR)


def link(path: Path, target: str) -> None:
    """Make *path* a symlink to *target*, at once in place of a file or link that has the name."""
    make_parents(path, 0o755)
    beside = path.with_name(f".{path.name}.{os.getpid()}")
    beside.unlink(missing_ok=True)
    beside.symlink_to(target)
    try:
        beside.replace(path)
    except BaseException:
        beside.unlink()
        raise


def own(path: Path, user: str | int, group: str | int | None, *, recursive: bool) -> None:
    """Give *path* to *user* and *group*, by name or number; without *group*, to the user's own."""
    try:
        uid = user if isinstance(user, int) else pwd.getpwnam(user).pw_uid
        if group is None:
            gid = pwd.getpwuid(uid).pw_gid
        else:
            gid = group if isinstance(group, int) else grp.getgrnam(group).gr_gid
    except KeyError as error:
        raise OSError(errno.EINVAL, str(error.args[0])) from error
    for one in (path, *(path.rglob("*") if recursive else ())):
        os.chown(one, uid, gid, follow_symlinks=False)


def find(path: Path, pattern: str, kind: str | None, depth: int | None) -> tuple[str, ...]:
    """The paths under *path* whose name matches the glob *pattern*, sorted.

    A directory that goes away during the walk, as a cgroup does, is no error.
    """
    path.stat()  # `os.walk` finds nothing where nothing is; this raises.
    found: list[str] = []
    for root, directories, names in os.walk(path):
        here = Path(root)
        for name in fnmatch.filter([*directories, *names], pattern):
            with contextlib.suppress(FileNotFoundError):
                if kind is None or info(here / name, follow=False)["kind"] == kind:
                    found.append(str(here / name))
        if depth is not None and len(here.relative_to(path).parts) + 1 >= depth:
            directories.clear()
    return tuple(sorted(found))


def mounts() -> tuple[MountInfo, ...]:
    """Every mount the agent sees, in the order the kernel lists them."""
    return tuple(
        {"path": one.mountpoint, "device": one.device, "filesystem": one.fstype, "options": tuple(one.opts.split(","))}
        for one in psutil.disk_partitions(all=True)
    )
