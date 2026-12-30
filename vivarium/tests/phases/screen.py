"""A guest's screen, read, typed on and pointed at from the host.

`desk` shows a root shell on tty1. What is typed reaches the shell, and
what the shell prints comes back through OCR: the command says
`$((40+2))`, so a screen that reads 42 read the output, not the echo of
the keys. Lowercase words: tesseract reads the console font's capitals
badly (measured: VIVARIUM came back as UIUARIUM). The pointer is read
back from the tablet's evdev in the guest.
Each claim has its negative: the text is absent before it is typed, a
wait for text that never comes fails with what OCR read, and `blind`,
with no display, refuses. `own` takes its own pictures, and one that is
not of its screen is refused.
"""

from __future__ import annotations

import re
import struct

import anyio
from vivarium_runner import Machine, MachineError, Machines

TOKEN = r"^answer 42$"
EV_KEY, EV_ABS, BTN_LEFT = 1, 3, 0x110


async def evdev(vm: Machine, device: str, count: int) -> list[tuple[int, int, int]]:
    """The next *count* events on *device*, as (type, code, value)."""
    out = (
        await vm.succeed(
            f"timeout 10 dd if=/dev/input/{device} bs=24 count={count} status=none | od -An -tx1 -v | tr -d ' \\n'"
        )
    ).stdout
    raw = bytes.fromhex(out.strip())
    return [struct.unpack("<qqHHi", raw[i : i + 24])[2:] for i in range(0, len(raw), 24)]


async def test(vms: Machines) -> None:
    desk, blind = vms.desk, vms.blind
    width, height = desk.screen.size

    await desk.screen.wait(r"root@desk", timeout=120)
    shot = await desk.screen.screenshot("prompt")
    data = shot.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", data[16:24]) != (width, height):
        raise AssertionError(f"{shot} is not a {width}x{height} PNG")
    print(f"[test] {shot.name}: {width}x{height} PNG, the prompt on it read by OCR")

    connector = "/sys/class/drm/card0-Virtual-1"
    edid = await desk.files.read_bytes(f"{connector}/edid")
    # The first timing's image size: two low bytes, then the high halves.
    size = edid[66] | edid[68] >> 4 << 8, edid[67] | (edid[68] & 0xF) << 8
    at_200_ppi = round(width / 200 * 25.4), round(height / 200 * 25.4)
    if size != at_200_ppi:
        raise AssertionError(f"the screen says it is {size} mm, not {at_200_ppi}")
    modes = (await desk.files.read_text(f"{connector}/modes")).split()
    if modes[:1] != [f"{width}x{height}"]:
        raise AssertionError(f"the screen prefers {modes[:3]}")
    connectors = (await desk.succeed("modetest -M virtio_gpu -c")).stdout
    if (told := re.search(r"Virtual-1\s+(\d+x\d+)", connectors)) is None or told[1] != "130x100":
        raise AssertionError(f"the kernel gives another size than 13x10 cm:\n{connectors}")
    print(f"[test] at 200 ppi the screen is {size[0]}x{size[1]} mm, and {told[1]} to a compositor")

    if await desk.screen.find(TOKEN):
        raise AssertionError(f"{TOKEN} is on the screen before anything was typed")
    await desk.screen.send_chars("echo answer $((40+2)) | tee /root/typed\n")
    found = await desk.screen.wait(TOKEN, timeout=60)
    typed = (await desk.files.read_text("/root/typed")).strip()
    if typed != "answer 42":
        raise AssertionError(f"the shell wrote {typed!r}")
    if not (0 <= found.left < width and 0 <= found.top < height):
        raise AssertionError(f"{found} is off the screen")
    print(f"[test] typed a command; the shell ran it and OCR read {found.text!r} at {found.center}")

    try:
        await desk.screen.wait(r"NEVER-ON-SCREEN", timeout=2)
    except MachineError as error:
        if "OCR read" not in str(error):
            raise
    else:
        raise AssertionError("waiting for text that is not there passed")
    print("[test] a wait for text that never comes fails, with what OCR read")

    # The tablet's evdev node appears a moment after boot, so wait for its
    # own Handlers line to carry an event before reading, or the parse
    # below is a race. awk keeps to the tablet's block (reset at the blank
    # line), so it does not match a neighbour's event node.
    await desk.wait_until_succeeds(
        "awk '/Virtio Tablet/{f=1} /^$/{f=0} f&&/Handlers=.*event/' /proc/bus/input/devices | grep -q event"
    )
    devices = await desk.files.read_text("/proc/bus/input/devices")
    block = next(b for b in devices.split("\n\n") if "Virtio Tablet" in b)
    # `Handlers=event4` when the tablet has no mouse handler, so a word
    # split never sees one that starts with `event`.
    node = re.search(r"\bevent\d+", block)
    if node is None:
        raise AssertionError(f"no event node for the tablet in {block!r}")
    tablet = node[0]

    own = vms.own
    await own.screen.wait(r"root@", timeout=120)  # OCR reads the `own` after it as `oun`.
    await own.screen.send_chars("clear; echo answer $((40+2))\n")
    found = await own.screen.wait(TOKEN, timeout=60)
    small = (await own.screen.shot("own", max_edge=512)).path.read_bytes()
    if struct.unpack(">II", small[16:24]) != (512, 384):
        raise AssertionError("a small picture of the guest's own is not 512x384")
    await own.files.write_text("/root/wrong-size", "")
    try:
        await own.screen.screenshot("wrong")
    except MachineError as error:
        if "640x480" not in str(error):
            raise
    else:
        raise AssertionError("a picture of another size passed as the screen's")
    await own.files.write_text("/root/no-picture", "")
    try:
        await own.screen.screenshot("none")
    except MachineError as error:
        if "display.capture" not in str(error) or "not up" not in str(error):
            raise
    else:
        raise AssertionError("a capture that fails gave a picture")
    if left := await own.files.find("/run", "vivarium-screen-*"):
        raise AssertionError(f"pictures stay in the guest: {left}")
    print(f"[test] own takes its own pictures: {found.text!r} at {found.center}; one of another size is refused")

    # Read the tablet's events while the click happens.
    captured: list[list[tuple[int, int, int]]] = []

    async def read() -> None:
        captured.append(await evdev(desk, tablet, 7))

    async with anyio.create_task_group() as group:
        group.start_soon(read)
        await anyio.sleep(1)
        await desk.screen.click(width - 1, height - 1)
    events = captured[0]
    wanted = [(EV_ABS, 0, 0x7FFF), (EV_ABS, 1, 0x7FFF), (EV_KEY, BTN_LEFT, 1), (EV_KEY, BTN_LEFT, 0)]
    seen = [event for event in events if event[0] != 0]
    if seen != wanted:
        raise AssertionError(f"{tablet} saw {seen}, not {wanted}")
    print(f"[test] a click at the bottom right corner reached {tablet} as the axis maximum and BTN_LEFT")

    # The guest owns its artifacts: a directory it turns into a symlink must not take the screenshot elsewhere.
    elsewhere = vms.artifacts / "elsewhere"
    elsewhere.mkdir()
    await desk.files.rename("/artifacts/screenshots", "/artifacts/kept")
    await desk.files.link("/artifacts/screenshots", str(elsewhere))
    try:
        await desk.screen.screenshot("planted")
    except MachineError as error:
        if "symlink" not in str(error):
            raise
    else:
        raise AssertionError("a screenshot went through the guest's symlink")
    if list(elsewhere.iterdir()):
        raise AssertionError(f"the guest's symlink took a screenshot to {elsewhere}")
    await desk.files.remove("/artifacts/screenshots")
    await desk.files.rename("/artifacts/kept", "/artifacts/screenshots")
    print("[test] a screenshot refuses the directory the guest made a symlink")

    try:
        await blind.screen.screenshot()
    except MachineError as error:
        if "vivarium.display.enable" not in str(error):
            raise
    else:
        raise AssertionError("a guest with no display took a screenshot")
    print(f"[test] {blind.name}, with no display, refuses a screenshot and names the option")
