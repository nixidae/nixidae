"""Host access to a directory a guest writes: no name in it leads the host elsewhere."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest
from vivarium_runner.guestdir import GuestPathError, open_file, read_file, write_file

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def share(tmp_path: Path) -> Path:
    path = tmp_path / "share"
    path.mkdir()
    return path


@pytest.fixture
def victim(tmp_path: Path) -> Path:
    path = tmp_path / "host" / "victim"
    path.parent.mkdir()
    path.write_bytes(b"precious")
    return path


def test_writes_make_what_is_missing_and_replace_what_is_there(share: Path) -> None:
    path = write_file(share, "screenshots/shot.png", b"a longer first image")
    assert path == share / "screenshots/shot.png"
    write_file(share, "screenshots/shot.png", b"second")
    assert path.read_bytes() == b"second"
    assert read_file(share, "screenshots/shot.png") == b"second"


def test_a_file_that_is_not_there_reads_as_none(share: Path) -> None:
    assert read_file(share, "bootloader.json") is None
    assert read_file(share, "absent/bootloader.json") is None


def test_a_symlink_in_the_place_of_the_file_is_refused(share: Path, victim: Path) -> None:
    (share / "console.raw").symlink_to(victim)
    with pytest.raises(GuestPathError):
        write_file(share, "console.raw", b"attacker")
    with pytest.raises(GuestPathError):
        open_file(share, "console.raw", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    with pytest.raises(GuestPathError):
        read_file(share, "console.raw")
    assert victim.read_bytes() == b"precious"


def test_a_symlink_in_the_place_of_a_directory_is_refused(share: Path, victim: Path) -> None:
    (share / "screenshots").symlink_to(victim.parent)
    for name in ("screenshots/victim", "screenshots/new.png", "screenshots/deeper/new.png"):
        with pytest.raises(GuestPathError):
            write_file(share, name, b"attacker")
    assert victim.read_bytes() == b"precious"
    assert os.listdir(victim.parent) == ["victim"]


def test_a_fifo_does_not_block_the_host(share: Path) -> None:
    os.mkfifo(share / "fifo")
    with pytest.raises(GuestPathError):
        write_file(share, "fifo", b"x")
    with pytest.raises(GuestPathError):
        read_file(share, "fifo")


@pytest.mark.parametrize("name", ["../host/victim", "a/../../host/victim", "/etc/hostname"])
def test_a_name_that_leaves_the_directory_is_refused(share: Path, victim: Path, name: str) -> None:
    with pytest.raises(GuestPathError):
        write_file(share, name, b"attacker")
    assert victim.read_bytes() == b"precious"
