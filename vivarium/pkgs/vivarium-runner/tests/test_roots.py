"""What a run holds open, which is what keeps it from a garbage collector."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from vivarium_runner import Machine, report
from vivarium_runner.backends.container import Container
from vivarium_runner.machine import MachineError
from vivarium_runner.roots import Roots

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="reads /proc, as Nix's runtime-root walk does on Linux")


def open_files() -> set[Path]:
    """What a collector's runtime-root walk reads for this process."""
    fds = Path("/proc/self/fd")
    found = set()
    for fd in os.listdir(fds):
        try:
            found.add(Path(os.readlink(fds / fd)))
        except OSError:
            continue
    return found


class ShownStore:
    """A guest's store that notes what was open when a path reached it."""

    def __init__(self) -> None:
        self.shown: list[str] = []
        self.open_then: set[Path] = set()

    async def add(self, paths: list[str]) -> list[str]:
        self.open_then = open_files()
        self.shown += paths
        return paths

    def remove(self) -> None:
        """The guest is gone."""


class Up(Machine):
    """A running guest with a store and no process."""

    def __init__(self, store: ShownStore | None) -> None:
        self.recorder = report.Report()
        self.on_console = self.on_command = None
        self.spec: Any = SimpleNamespace(
            name="one", nix_store=None, keep=None, control=SimpleNamespace(kind="agent"), backend="container"
        )
        self.backend = Container()
        self.kept = None
        self.roots = Roots()
        self._store: Any = store
        self._rundir = None
        self._watcher = self._conn = self._agent_sock = self._guest_sock = None

    async def _close_console(self) -> None:
        """No console."""

    async def _reap(self, grace: float, *, kill: bool = False) -> None:
        """No process."""

    async def _stop_process(self) -> None:
        """No process."""

    def _close_kept(self) -> None:
        """Nothing kept."""


@pytest.fixture
def paths(tmp_path: Path) -> dict[str, Path]:
    """One store path of each kind."""
    directory, file, link = tmp_path / "a-directory", tmp_path / "b-file", tmp_path / "c-link"
    directory.mkdir()
    file.write_text("")
    link.symlink_to(directory)
    return {"directory": directory, "file": file, "link": link}


def test_a_held_spec_is_an_open_file_through_its_link(tmp_path: Path) -> None:
    """The run names its spec through a `result` link; the root is the file."""
    spec = tmp_path / "spec.json"
    spec.write_text("{}")
    link = tmp_path / "result"
    link.symlink_to(spec)
    roots = Roots()
    roots.hold(link)
    roots.hold(spec)
    assert roots.held == [spec]
    assert spec in open_files()
    roots.close()
    assert spec not in open_files()


@pytest.mark.parametrize("kind", ["directory", "file", "link"])
def test_a_store_path_of_each_kind_is_held_as_itself(paths: dict[str, Path], kind: str) -> None:
    """A store path that is a link is a path of its own: its target does not keep it."""
    roots = Roots()
    roots.hold_paths([str(paths[kind])])
    assert paths[kind] in open_files()
    roots.close()
    assert paths[kind] not in open_files()


def test_a_guest_holds_added_paths_until_it_is_down(paths: dict[str, Path]) -> None:
    store = ShownStore()
    guest = Up(store)
    wanted = set(paths.values())

    async def main() -> None:
        await guest.add_paths([str(path) for path in paths.values()])
        assert wanted <= store.open_then, "the guest saw a path that a collection could delete"
        assert wanted <= open_files()
        await guest.shutdown()

    anyio.run(main)
    assert not wanted & open_files()


def test_a_guest_that_sees_the_whole_store_holds_them_too(paths: dict[str, Path]) -> None:
    guest = Up(None)
    anyio.run(guest.add_paths, [str(paths["directory"])])
    assert paths["directory"] in open_files()
    guest.roots.close()


def test_a_closure_is_held_by_its_info_alone(tmp_path: Path, paths: dict[str, Path]) -> None:
    """The closureInfo refers to every path in it, so a large closure costs one descriptor."""
    info = tmp_path / "closure-info"
    info.mkdir()
    (info / "store-paths").write_text(f"{paths['directory']}\n{paths['file']}\n")
    store = ShownStore()
    guest = Up(store)
    anyio.run(guest.add_closure, str(info))
    assert store.shown == [str(paths["directory"]), str(paths["file"]), str(info)]
    assert info in store.open_then
    assert guest.roots.held == [info]
    guest.roots.close()


def test_a_path_the_host_lacks_is_refused(tmp_path: Path) -> None:
    store = ShownStore()
    with pytest.raises(MachineError, match="gone"):
        anyio.run(Up(store).add_paths, [str(tmp_path / "gone")])
    assert store.shown == []
