"""When `vm.screen.wait` ends, with programs that stand in for tesseract and magick."""

from __future__ import annotations

import contextlib
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from vivarium_runner import MachineError, Screen
from vivarium_runner.capability import Controls, Screen as Device

if TYPE_CHECKING:
    from vivarium_runner import Machine
    from vivarium_runner.display import InputEvent

pytestmark = pytest.mark.anyio

HEAD = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext"


class FakeDevice:
    def __init__(self) -> None:
        self.frames = 0

    async def screendump(self, path: Path, png: bool = True) -> None:
        self.frames += 1
        path.write_bytes(b"P6\n1 1\n255\n\x00\x00\x00")

    async def sendkey(self, keys: str) -> None: ...

    async def input(self, events: list[InputEvent], pointer: bool = False) -> None: ...


def program(path: Path, body: str) -> Path:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


def screen(tmp_path: Path, device: FakeDevice, raw: str, others: str) -> Screen:
    """*raw* and *others* are what the shell does for the raw picture and for the preprocessed ones."""
    pids = tmp_path / "pids"
    tesseract = program(
        tmp_path / "tesseract",
        f'echo $$ >> {pids}\ncase "$1" in *.ppm) {raw} ;; *) {others} ;; esac',
    )
    magick = program(tmp_path / "magick", 'for out; do :; done\nprintf "P5\\n1 1\\n255\\n0" > "$out"')
    fake = SimpleNamespace(
        name="a",
        rundir=tmp_path,
        artifacts=tmp_path,
        controls=Controls(screen=Device(device, 1, 1, True, None, (tesseract, magick))),
        recorder=SimpleNamespace(waiting=lambda *_: contextlib.nullcontext()),
    )
    return Screen(cast("Machine", fake))


def says(text: str) -> str:
    return rf"printf '%s\n5\t1\t1\t1\t1\t1\t0\t0\t9\t9\t90\t%s\n' '{HEAD}' '{text}'"


STUCK = "exec sleep 600"


def alive(tmp_path: Path) -> list[int]:
    return [pid for pid in map(int, (tmp_path / "pids").read_text().split()) if Path(f"/proc/{pid}").exists()]


async def test_text_in_the_raw_picture_needs_no_other_reading(tmp_path: Path) -> None:
    found = await screen(tmp_path, FakeDevice(), says("ready"), STUCK).wait("ready", timeout=20)
    assert found.text == "ready"
    assert len((tmp_path / "pids").read_text().split()) == 1


async def test_text_only_a_preprocessed_picture_has_is_found(tmp_path: Path) -> None:
    assert (
        await screen(tmp_path, FakeDevice(), says("reody"), says("ready")).wait("ready", timeout=20)
    ).text == "ready"


async def test_a_stuck_reading_does_not_hold_the_wait(tmp_path: Path) -> None:
    started = time.monotonic()
    with pytest.raises(MachineError, match=r"(?s)OCR read:\n--- raw picture\nother") as failed:
        await screen(tmp_path, FakeDevice(), says("other"), STUCK).wait("ready", timeout=1)
    assert time.monotonic() - started < 10
    assert "timed out" in str(failed.value)
    assert alive(tmp_path) == []


async def test_a_wait_with_no_reading_at_all_says_so(tmp_path: Path) -> None:
    with pytest.raises(MachineError, match="no reading ended in time"):
        await screen(tmp_path, FakeDevice(), STUCK, STUCK).wait("ready", timeout=1)


async def test_a_stuck_reading_is_given_up_and_the_next_frame_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("vivarium_runner.ocr.READ_WITHIN", 0.5)
    device = FakeDevice()
    # Stuck on the first frame only.
    once = tmp_path / "once"
    raw = f"if [ -e {once} ]; then {says('ready')}; else touch {once}; {STUCK}; fi"
    assert (await screen(tmp_path, device, raw, says("other")).wait("ready", timeout=20)).text == "ready"
    assert device.frames == 2
    assert alive(tmp_path) == []


async def test_read_keeps_the_place_of_a_reading_it_gave_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vivarium_runner.ocr.READ_WITHIN", 0.5)
    read = await screen(tmp_path, FakeDevice(), STUCK, says("other")).read()
    assert [(one.picture, one.gave_up, one.text) for one in read] == [
        ("raw", True, ""),
        ("positive", False, "other"),
        ("negative", False, "other"),
    ]
