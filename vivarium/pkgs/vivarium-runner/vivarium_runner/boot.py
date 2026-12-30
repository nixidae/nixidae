"""What a guest boots, the same for every backend.

`vivarium.boot` in Nix: the backend's module and the guest kind's module
write it, and each backend takes the parts it can boot.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Final, NotRequired, TypedDict

from .spec import closed


@closed
class KernelJson(TypedDict):
    """`vivarium.boot.kernel`."""

    image: str
    vmlinux: str | None
    initrd: str | None
    cmdline: str
    smp: NotRequired[bool]


@closed
class FirmwareJson(TypedDict):
    """`vivarium.boot.firmware`."""

    code: str
    variables: str
    esp: str
    smm: bool


@closed
class RootJson(TypedDict):
    """`vivarium.boot.root`."""

    format: str
    partition: int | None


@closed
class BootJson(TypedDict):
    """`vivarium.boot`."""

    system: str | None
    init: str | None
    kernel: KernelJson | None
    firmware: FirmwareJson | None
    root: RootJson | None


@closed
class DisplayJson(TypedDict):
    """`vivarium.display`, when enabled: the screen's size in pixels, what points at it, and what draws it."""

    width: int
    height: int
    pointer: bool
    touch: bool
    mouse: bool
    gpu: bool
    capture: list[str] | None


class BootspecJson(TypedDict):
    """The part of an `org.nixos.bootspec.v1` document the runner reads.

    The guest's bootloader writes it, so its shape is Nix's: no `closed`.
    """

    kernel: str
    initrd: str
    kernelParams: list[str]
    toplevel: str


STORE: Final = Path("/nix/store")


def parse_bootspec(text: bytes, store: Path = STORE) -> BootspecJson:
    """The bootspec a guest wrote, once its kernel and initrd are files of the host's *store*.

    The backend opens both on the host as the runner's user, so any other path
    hands the guest a file it cannot read itself. The store is world-readable
    and immutable: a path checked here stays what it was.

    Raises ValueError for a document of another shape, or another path.
    """
    try:
        found = json.loads(text)["org.nixos.bootspec.v1"]
        spec = BootspecJson(
            kernel=str(found["kernel"]),
            initrd=str(found["initrd"]),
            kernelParams=[str(param) for param in found["kernelParams"]],
            toplevel=str(found["toplevel"]),
        )
    except (KeyError, TypeError) as error:
        raise ValueError(f"no org.nixos.bootspec.v1 document: {error!r}") from error
    for named in (spec["kernel"], spec["initrd"]):
        path = Path(named)
        # Both: a store path can be a symlink out of the store, and a path outside can be one into it.
        if ".." in path.parts or not path.is_relative_to(store):
            raise ValueError(f"{named} is not in {store}")
        try:
            real = path.resolve(strict=True)
        except OSError as error:
            raise ValueError(f"{named} is not on the host: {error.strerror}") from error
        if not real.is_relative_to(store.resolve()) or not real.is_file():
            raise ValueError(f"{named} is not a file in {store}")
    return spec


@dataclass(frozen=True)
class Kernel:
    """A kernel the backend loads itself, with no bootloader in between."""

    image: Path
    """The kernel a bootloader names: a bzImage on x86_64."""
    vmlinux: Path | None
    """The same kernel as an ELF, for a backend that loads only that (krun).
    None when nothing built it, or when a bootloader chose another kernel."""
    initrd: Path | None
    cmdline: str
    """The parameters, without `init=`: `Boot.cmdline` adds that."""
    smp: bool = False
    """A UML kernel built with SMP: the UML backend passes `ncpus=` from
    `cpus`, a parameter a uniprocessor kernel does not have."""

    @classmethod
    def from_json(cls, data: KernelJson) -> Kernel:
        return cls(
            image=Path(data["image"]),
            vmlinux=_maybe(data["vmlinux"]),
            initrd=_maybe(data["initrd"]),
            cmdline=data["cmdline"],
            smp=data.get("smp", False),
        )


@dataclass(frozen=True)
class Firmware:
    """UEFI firmware, its variable store's first state, and the ESP image."""

    code: Path
    variables: Path
    """Copied once per run: the copy outlives each reboot, as NVRAM does."""
    esp: Path
    smm: bool
    """The code runs only with System Management Mode, and only SMM code
    may write the variable store. Secure Boot firmware needs this, so that
    the guest's OS cannot write the Secure Boot keys directly."""

    @classmethod
    def from_json(cls, data: FirmwareJson) -> Firmware:
        return cls(
            code=Path(data["code"]),
            variables=Path(data["variables"]),
            esp=Path(data["esp"]),
            smm=data["smm"],
        )


class RootFormat(StrEnum):
    """How a guest kind's root image is stored."""

    RAW = "raw"
    QCOW2 = "qcow2"
    SQUASHFS = "squashfs"
    """Read-only: the kind's initrd overlays it."""


@dataclass(frozen=True)
class Root:
    """A guest kind's own root image (`vivarium.rootImage`): not one vivarium built."""

    format: RootFormat
    partition: int | None
    """The partition that holds the root filesystem. None: the kind's
    initrd finds the root, or its bootloader does."""

    @classmethod
    def from_json(cls, data: RootJson) -> Root:
        return cls(format=RootFormat(data["format"]), partition=data["partition"])


@dataclass(frozen=True)
class Boot:
    """What a guest boots.

    A guest on firmware boots its first system straight from `kernel`, and
    later systems through its own bootloader on the ESP: see `rebooted`.
    """

    system: str | None
    """The NixOS system: its `init` is PID 1. None for a guest kind with its
    own init, named in `kernel.cmdline`."""
    kernel: Kernel | None
    """None: the firmware's bootloader picks the kernel, or the root image's
    bootloader does, or there is no kernel to boot (a container)."""
    firmware: Firmware | None
    root: Root | None = None
    """None: the root image is the NixOS image vivarium built."""
    program: str | None = None
    """PID 1 of a guest kind with its own init and no kernel to name it (a
    container). None: `system`'s init, or the one in `kernel.cmdline`."""

    @classmethod
    def from_json(cls, data: BootJson) -> Boot:
        kernel, firmware, root = data["kernel"], data["firmware"], data["root"]
        return cls(
            system=data["system"],
            kernel=Kernel.from_json(kernel) if kernel is not None else None,
            firmware=Firmware.from_json(firmware) if firmware is not None else None,
            root=Root.from_json(root) if root is not None else None,
            program=data["init"],
        )

    @property
    def init(self) -> str | None:
        if self.program is not None:
            return self.program
        return f"{self.system}/init" if self.system is not None else None

    def cmdline(self, kernel: Kernel) -> str:
        """*kernel*'s parameters, with this boot's `init=`."""
        return kernel.cmdline if self.init is None else f"{kernel.cmdline} init={self.init}"

    def with_image(self, image: Path) -> Boot:
        """This boot with *image* as its kernel: `--kernel`.

        Raises ValueError when the guest names no kernel: its firmware or its
        root image's bootloader picks one.
        """
        if self.kernel is None:
            raise ValueError("the guest's bootloader picks its kernel, so there is none to replace")
        return replace(self, kernel=replace(self.kernel, image=image))

    def rebooted(self, chosen: BootspecJson | None) -> Boot:
        """The boot after the guest reboots, given what its bootloader chose.

        Firmware boots whatever its bootloader picks. A direct boot takes
        the bootloader's system, or boots this one again when the guest
        wrote no choice. The ELF form of the kernel stays only while the
        kernel stays.
        """
        if self.firmware is not None:
            return replace(self, system=None, kernel=None)
        if chosen is None:
            return self
        image = Path(chosen["kernel"])
        vmlinux = self.kernel.vmlinux if self.kernel is not None and self.kernel.image == image else None
        return replace(
            self,
            system=chosen["toplevel"],
            kernel=Kernel(
                image=image,
                vmlinux=vmlinux,
                initrd=Path(chosen["initrd"]),
                cmdline=" ".join(chosen["kernelParams"]),
            ),
        )


@dataclass(frozen=True)
class Display:
    """A guest's screen: its size in pixels, what points at it, and whether the host's GPU draws it."""

    width: int
    height: int
    pointer: bool
    touch: bool
    mouse: bool
    gpu: bool
    capture: tuple[str, ...] | None
    """The guest's command for a picture of it, when QEMU takes none."""

    @classmethod
    def from_json(cls, data: DisplayJson) -> Display:
        return cls(
            width=data["width"],
            height=data["height"],
            pointer=data["pointer"],
            touch=data["touch"],
            mouse=data["mouse"],
            gpu=data["gpu"],
            capture=None if data["capture"] is None else tuple(data["capture"]),
        )


def _maybe(path: str | None) -> Path | None:
    return Path(path) if path is not None else None
