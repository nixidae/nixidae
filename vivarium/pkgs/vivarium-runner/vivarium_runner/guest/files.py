"""``vm.files``: the guest's files, directories and mounts, with no shell between."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from .answer import answer

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from vivarium_agent.channel import AgentRpc, FileInfo, FileKind, MountInfo

    from ..machine import Machine

ANSWER: Final = 60
"""Seconds one file call may take: a file of the guest's own disk."""

TREE: Final = 600
"""Seconds a call that goes through a whole tree may take."""


@dataclass(frozen=True, slots=True)
class Files:
    """A guest's files, as root: ``vm.files``.

    A call that the guest's kernel refuses raises :exc:`~vivarium_runner.MachineError` with its reason. Keep a file
    under 256 MiB: a larger one breaks the agent's connection. ``/artifacts`` carries those.
    """

    vm: Machine

    async def _ask[T](self, what: str, call: Callable[[AgentRpc], Awaitable[T]]) -> T:
        return await answer(self.vm, what, call, ANSWER)

    async def exists(self, path: str) -> bool:
        """Whether *path* is there. A symlink to nothing is not."""
        return await self._ask(f"exists {path}", lambda agent: agent.exists(path))

    async def stat(self, path: str, *, follow: bool = True) -> FileInfo:
        """Kind, size, mode, owner, inode and time of *path*; of a symlink itself without *follow*."""
        return await self._ask(f"stat {path}", lambda agent: agent.file_info(path, follow))

    async def wait(self, path: str, kind: FileKind | None = None, timeout: float = 120) -> None:
        """Wait until *path* is there, and is a *kind* when one is given: a socket a service makes, say."""

        async def there() -> bool | None:
            if not await self.exists(path):
                return None
            return True if kind is None or (await self.stat(path))["kind"] == kind else None

        await self.vm.until(f"{kind or 'path'} {path}", there, timeout, poll=0.2)

    async def read_bytes(self, path: str) -> bytes:
        """All of *path*, unchanged."""
        return await self._ask(f"read {path}", lambda agent: agent.read_file(path))

    async def read_text(self, path: str) -> str:
        """:meth:`read_bytes` as UTF-8."""
        return (await self.read_bytes(path)).decode()

    async def write_bytes(self, path: str, data: bytes, mode: int = 0o644, parents: int = 0o755) -> None:
        """Make *path* hold *data*, with *mode*.

        Whole or not at all, so a unit that waits for the file never reads half of it. Missing directories get the
        mode *parents*. No event records *data*, so a secret may go this way.
        """
        await self._ask(f"write {path}", lambda agent: agent.write_file(path, data, mode, parents))

    async def write_text(self, path: str, text: str, mode: int = 0o644, parents: int = 0o755) -> None:
        """:meth:`write_bytes` of *text* as UTF-8."""
        await self.write_bytes(path, text.encode(), mode, parents)

    async def write_kernel(self, path: str, value: str) -> None:
        """Write *value* into a file the kernel serves, under ``/proc`` or ``/sys``.

        Into the file that is there, where :meth:`write_text` would put a new one in its place.
        """
        await self._ask(f"write {path}", lambda agent: agent.append_file(path, value.encode()))

    async def append_text(self, path: str, text: str) -> None:
        """Add *text* at the end of *path*, which it creates when missing."""
        await self._ask(f"append {path}", lambda agent: agent.append_file(path, text.encode()))

    async def read_link(self, path: str) -> str:
        """What the symlink *path* names, as written."""
        return await self._ask(f"read_link {path}", lambda agent: agent.read_link(path))

    async def resolve(self, path: str) -> str:
        """*path* with every symlink followed, as ``readlink -f``; raises when nothing is there."""
        return await self._ask(f"resolve {path}", lambda agent: agent.resolve_path(path))

    async def names(self, path: str) -> tuple[str, ...]:
        """The names in the directory *path*, sorted."""
        return await self._ask(f"names {path}", lambda agent: agent.list_directory(path))

    async def make_directory(self, path: str, mode: int = 0o755) -> None:
        """Make *path* a directory, as ``mkdir -p``: each one that is missing gets *mode*."""
        await self._ask(f"make_directory {path}", lambda agent: agent.make_directory(path, mode))

    async def remove(self, path: str, *, recursive: bool = False) -> None:
        """Remove *path*, a directory with all it holds only when *recursive*. One that is not there is no error."""
        await self._ask(f"remove {path}", lambda agent: agent.remove_path(path, recursive))

    async def rename(self, path: str, target: str) -> None:
        """Give *path* the name *target*, on the same filesystem, in place of what has it."""
        await self._ask(f"rename {path} {target}", lambda agent: agent.rename_path(path, target))

    async def copy(self, source: str, target: str) -> None:
        """Make *target* a copy of *source*, a file or a whole directory, that its owner can write.

        So a copy of a store path can be changed. Symlinks stay symlinks, and missing directories above *target* are
        made. A directory *target* must not be there yet: :meth:`remove` it first.
        """
        await answer(self.vm, f"copy {source} {target}", lambda agent: agent.copy_path(source, target), TREE)

    async def link(self, path: str, target: str) -> None:
        """Make *path* a symlink to *target*, as ``ln -sfn``: at once in place of the file or link that has the name."""
        await self._ask(f"link {path} {target}", lambda agent: agent.make_link(path, target))

    async def set_mode(self, path: str, mode: int) -> None:
        """Give *path* the permission bits *mode*, such as ``0o600``."""
        await self._ask(f"set_mode {path} {mode:#o}", lambda agent: agent.set_mode(path, mode))

    async def set_owner(
        self, path: str, user: str | int, group: str | int | None = None, *, recursive: bool = False
    ) -> None:
        """Give *path*, with all it holds when *recursive*, to *user* and *group*: a name of the guest, or a number.

        Without *group*, to the user's own group. Of a symlink, the link itself changes hands.
        """
        await answer(
            self.vm, f"set_owner {path} {user}", lambda agent: agent.set_owner(path, user, group, recursive), TREE
        )

    async def find(
        self, path: str, pattern: str = "*", *, kind: FileKind | None = None, depth: int | None = None
    ) -> tuple[str, ...]:
        """The paths under the directory *path* whose name matches the glob *pattern*, sorted.

        Only those that are a *kind*, when one is given; a symlink is one itself. *depth* 1 is *path*'s own entries.
        """
        return await answer(
            self.vm, f"find {path} {pattern}", lambda agent: agent.find_paths(path, pattern, kind, depth), TREE
        )

    async def mounts(self) -> tuple[MountInfo, ...]:
        """Every mount, in the order the kernel lists them: the last one on a path is the one in use."""
        return await self._ask("mounts", lambda agent: agent.mounts())

    async def mount(self, path: str) -> MountInfo | None:
        """The mount in use on *path* itself, or ``None`` when *path* is no mount point."""
        return next((one for one in reversed(await self.mounts()) if one["path"] == path), None)
