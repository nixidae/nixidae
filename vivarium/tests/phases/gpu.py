"""A guest that draws on the host's GPU, and takes its own pictures.

weston draws on virgl, not on a software driver, and a terminal's text comes
back through `vivarium.display.capture` and OCR. The negative: QEMU's own
screendump cannot read that screen, which is why the option exists.
"""

from __future__ import annotations

import struct

from vivarium_runner import FileKind, Machines
from vivarium_runner.capability import ControlError

RUNTIME = {"XDG_RUNTIME_DIR": "/run/weston", "WAYLAND_DISPLAY": "wayland-1"}


async def test(vms: Machines) -> None:
    desk = vms.desk
    await desk.files.wait("/run/weston/wayland-1", FileKind.SOCKET)
    drawn = (await desk.succeed("eglinfo -B -p wayland", env=RUNTIME)).stdout
    if "virgl" not in drawn or "llvmpipe" in drawn:
        raise AssertionError(f"the guest does not draw on the host's GPU:\n{drawn}")
    print("[test] weston's clients draw with virgl")

    await desk.units.run(
        "terminal", ["weston-terminal", "--fullscreen", "--font-size=24", "--shell=/etc/answer"], env=RUNTIME
    )
    found = await desk.screen.wait(r"answer 42", timeout=60)
    small = (await desk.screen.shot("gpu", max_edge=512)).path.read_bytes()
    if (size := struct.unpack(">II", small[16:24])) != (512, 384):
        raise AssertionError(f"a small picture of {size}")
    print(f"[test] the guest's own picture says {found.text!r} at {found.center}")

    screen = desk.controls.screen
    if screen is None or desk.rundir is None:
        raise AssertionError("the guest has no screen")
    try:
        await screen.device.screendump(desk.rundir / "qemu.png")
    except ControlError as error:
        if "no surface" not in str(error):
            raise
        print(f"[test] QEMU cannot take it: {error}")
    else:
        raise AssertionError("QEMU took a picture of a frame on the GPU: `capture` is needed no more")
