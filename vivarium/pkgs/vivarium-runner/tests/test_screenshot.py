from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from vivarium_runner.machine import MachineError, _write_no_symlink

if TYPE_CHECKING:
    from pathlib import Path


def test_writes_to_an_absent_path(tmp_path: Path) -> None:
    dst = tmp_path / "shot.png"
    _write_no_symlink(b"image", dst)
    assert dst.read_bytes() == b"image"


def test_overwrites_a_regular_file(tmp_path: Path) -> None:
    dst = tmp_path / "shot.png"
    dst.write_bytes(b"old")
    _write_no_symlink(b"new", dst)
    assert dst.read_bytes() == b"new"


def test_refuses_to_follow_a_symlink(tmp_path: Path) -> None:
    """A guest-planted symlink must not redirect the write onto the host file
    it points at (nixidae/security#46)."""
    victim = tmp_path / "victim"
    victim.write_bytes(b"precious")
    dst = tmp_path / "shot.png"
    dst.symlink_to(victim)
    with pytest.raises(MachineError):
        _write_no_symlink(b"attacker", dst)
    assert victim.read_bytes() == b"precious"
