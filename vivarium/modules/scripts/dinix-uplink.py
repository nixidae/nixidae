"""vivarium-dinix-uplink BUSYBOX SCRIPT MAC MTU [MODPROBE...]: name the uplink's NIC `vec0`, and lease its address.

The NIC is the one with MAC, renamed as NixOS's networkd does it. It ends as
`udhcpc`, which keeps the lease and is the service's process. MODPROBE is
the command that loads the NIC's modules, for a kernel that has them apart.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

DEVICE = "vec0"
NICS = Path("/sys/class/net")


def nic(mac: str) -> str | None:
    return next((dev.name for dev in sorted(NICS.iterdir()) if (dev / "address").read_text().strip() == mac), None)


def main(argv: list[str]) -> None:
    busybox, script, mac, mtu, *modprobe = argv

    def ip(*words: str) -> None:
        subprocess.run([busybox, "ip", "link", "set", *words], check=True)

    if modprobe:
        subprocess.run(modprobe, check=True)
    name = nic(mac)
    if name is None:
        sys.exit(f"no NIC has the uplink's MAC, {mac}")
    ip("lo", "up")
    if name != DEVICE:
        ip(name, "name", DEVICE)
    ip(DEVICE, "mtu", mtu, "up")
    os.execv(busybox, ["udhcpc", "-f", "-i", DEVICE, "-s", script])


if __name__ == "__main__":
    main(sys.argv[1:])
