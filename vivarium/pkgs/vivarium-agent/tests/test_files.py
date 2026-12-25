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


def test_a_symlink_is_followed_only_when_asked(tmp_path: Path) -> None:
    (tmp_path / "file").write_bytes(b"four")
    (tmp_path / "link").symlink_to("file")
    followed = files.info(tmp_path / "link", follow=True)
    assert (followed["kind"], followed["size"]) == ("file", 4)
    assert files.info(tmp_path / "link", follow=False)["kind"] == "symlink"


def test_the_mode_is_the_permission_bits_alone(tmp_path: Path) -> None:
    (tmp_path / "sticky").mkdir()
    (tmp_path / "sticky").chmod(0o1777)
    found = files.info(tmp_path / "sticky", follow=True)
    assert (found["kind"], found["mode"]) == ("directory", 0o1777)


def test_a_directory_over_a_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("kept")
    with pytest.raises(NotADirectoryError):
        files.make_directory(tmp_path / "file", 0o755)
    files.make_directory(tmp_path / "a/b", 0o750)
    files.make_directory(tmp_path / "a/b", 0o755)
    assert mode(tmp_path / "a/b") == 0o750


def test_a_remove_takes_the_link_and_leaves_what_it_names(tmp_path: Path) -> None:
    (tmp_path / "kept").mkdir()
    (tmp_path / "kept/file").write_text("")
    (tmp_path / "link").symlink_to("kept")
    files.remove(tmp_path / "link", recursive=True)
    assert (tmp_path / "kept/file").exists()
    files.remove(tmp_path / "link", recursive=False)
    with pytest.raises(OSError, match="not empty"):
        files.remove(tmp_path / "kept", recursive=False)
    files.remove(tmp_path / "kept", recursive=True)
    assert list(tmp_path.iterdir()) == []


def test_an_append_makes_the_file_and_then_adds(tmp_path: Path) -> None:
    files.append(tmp_path / "log", b"one\n")
    files.append(tmp_path / "log", b"two\n")
    assert (tmp_path / "log").read_bytes() == b"one\ntwo\n"


def test_the_root_is_a_mount() -> None:
    assert "/" in [one["path"] for one in files.mounts()]
