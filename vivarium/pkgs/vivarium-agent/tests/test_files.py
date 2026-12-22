"""What `files.write` leaves on disk."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from vivarium_agent import files


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_the_file_and_each_new_directory_get_their_modes(tmp_path: Path) -> None:
    before = os.umask(0o077)
    try:
        files.write(tmp_path / "a/b/secret", b"\x00\xff", 0o644, 0o750)
    finally:
        os.umask(before)
    assert (tmp_path / "a/b/secret").read_bytes() == b"\x00\xff"
    assert [mode(tmp_path / part) for part in ("a", "a/b", "a/b/secret")] == [0o750, 0o750, 0o644]


def test_a_directory_that_exists_keeps_its_mode(tmp_path: Path) -> None:
    (tmp_path / "kept").mkdir(mode=0o700)
    files.write(tmp_path / "kept/file", b"", 0o600, 0o755)
    assert mode(tmp_path / "kept") == 0o700


def test_a_write_that_fails_leaves_the_old_file_and_no_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "file"
    target.write_text("old")

    def refused(_fd: int, _mode: int) -> None:
        raise PermissionError(1, "refused")

    monkeypatch.setattr(os, "fchmod", refused)
    with pytest.raises(PermissionError):
        files.write(target, b"new", 0o600, 0o755)
    assert target.read_text() == "old"
    assert list(tmp_path.iterdir()) == [target]
