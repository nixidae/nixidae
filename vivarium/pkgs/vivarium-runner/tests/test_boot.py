"""What a guest boots after it reboots: `Boot.rebooted`, without a guest."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest
from vivarium_runner.boot import Boot, BootspecJson, Firmware, Kernel, parse_bootspec

KERNEL = Kernel(
    image=Path("/nix/store/k/bzImage"),
    vmlinux=Path("/nix/store/v/vmlinux"),
    initrd=Path("/nix/store/i/initrd"),
    cmdline="console=ttyS0",
)
FIRST = Boot(system="/nix/store/first", kernel=KERNEL, firmware=None)


def chosen(kernel: str = "/nix/store/k/bzImage") -> BootspecJson:
    return {
        "kernel": kernel,
        "initrd": "/nix/store/j/initrd",
        "kernelParams": ["console=ttyS0", "quiet"],
        "toplevel": "/nix/store/second",
    }


def test_the_init_follows_the_system() -> None:
    assert FIRST.cmdline(KERNEL) == "console=ttyS0 init=/nix/store/first/init"
    own = Boot(system=None, kernel=replace(KERNEL, cmdline="init=/dinix-boot"), firmware=None)
    assert own.kernel is not None and own.cmdline(own.kernel) == "init=/dinix-boot"


def test_no_choice_boots_the_same_again() -> None:
    assert FIRST.rebooted(None) is FIRST


def test_the_bootloader_s_choice_is_booted() -> None:
    after = FIRST.rebooted(chosen())
    assert after.system == "/nix/store/second"
    assert after.kernel == Kernel(
        image=KERNEL.image, vmlinux=KERNEL.vmlinux, initrd=Path("/nix/store/j/initrd"), cmdline="console=ttyS0 quiet"
    )


def test_another_kernel_drops_the_elf() -> None:
    """Nothing built the new kernel's ELF, so krun refuses the boot."""
    after = FIRST.rebooted(chosen(kernel="/nix/store/other/bzImage"))
    assert after.kernel is not None and after.kernel.vmlinux is None


def test_firmware_picks_after_the_first_boot() -> None:
    firmware = Firmware(code=Path("/c"), variables=Path("/v"), esp=Path("/e"), smm=False)
    after = replace(FIRST, firmware=firmware).rebooted(chosen())
    assert after == Boot(system=None, kernel=None, firmware=firmware)


@pytest.fixture
def store(tmp_path: Path) -> Path:
    path = tmp_path / "store"
    for name in ("k/bzImage", "i/initrd"):
        (path / name).parent.mkdir(parents=True)
        (path / name).touch()
    return path


def document(kernel: str, initrd: str) -> bytes:
    spec = {"kernel": kernel, "initrd": initrd, "kernelParams": ["quiet"], "toplevel": "/nix/store/t"}
    return json.dumps({"org.nixos.bootspec.v1": spec}).encode()


def test_a_bootspec_in_the_store_is_read(store: Path) -> None:
    spec = parse_bootspec(document(f"{store}/k/bzImage", f"{store}/i/initrd"), store)
    assert (spec["kernel"], spec["initrd"]) == (f"{store}/k/bzImage", f"{store}/i/initrd")
    assert spec["kernelParams"] == ["quiet"]


@pytest.mark.parametrize("place", ["outside", "dotdot", "link-out", "link-in", "absent", "directory"])
def test_a_bootspec_that_names_another_host_file_is_refused(store: Path, tmp_path: Path, place: str) -> None:
    secret = tmp_path / "secret"
    secret.touch()
    (store / "link").symlink_to(secret)
    (tmp_path / "link").symlink_to(store / "i/initrd")
    named = {
        "outside": f"{secret}",
        "dotdot": f"{store}/../secret",
        "link-out": f"{store}/link",
        "link-in": f"{tmp_path}/link",
        "absent": f"{store}/absent/initrd",
        "directory": f"{store}/i",
    }[place]
    with pytest.raises(ValueError, match=re.escape(named)):
        parse_bootspec(document(f"{store}/k/bzImage", named), store)
    with pytest.raises(ValueError, match=re.escape(named)):
        parse_bootspec(document(named, f"{store}/i/initrd"), store)


@pytest.mark.parametrize("text", [b"", b"[]", b"{}", b'{"org.nixos.bootspec.v1": {}}', b"\xff"])
def test_a_document_of_another_shape_is_refused(text: bytes) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 -- each shape has its own message
        parse_bootspec(text)
