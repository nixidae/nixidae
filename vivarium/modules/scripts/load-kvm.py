"""vivarium-load-kvm MODPROBE: load the KVM module of this processor."""

from __future__ import annotations

import os
import sys
from pathlib import Path

MODULES = {"vmx": "kvm_intel", "svm": "kvm_amd"}
"""The processor flag each module needs."""


def flags(cpuinfo: str) -> set[str]:
    return {flag for line in cpuinfo.splitlines() if line.startswith("flags") for flag in line.split()}


def main(argv: list[str]) -> None:
    present = flags(Path("/proc/cpuinfo").read_text())
    for flag, module in MODULES.items():
        if flag in present:
            os.execv(argv[0], ["modprobe", module])
    sys.exit(
        "the guest CPU has neither vmx nor svm: enable nesting on the host,"
        " /sys/module/kvm_{intel,amd}/parameters/nested"
    )


if __name__ == "__main__":
    main(sys.argv[1:])
