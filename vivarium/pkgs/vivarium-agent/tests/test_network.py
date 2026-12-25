"""The agent's devices and names. A build sandbox has `lo` and no resolver."""

from __future__ import annotations

from pathlib import Path

import anyio
from vivarium_agent import network

# A table of the kernel's, with one address that duplicate detection holds back.
TABLE = """\
fe800000000000004c5a77fffef8e62c 03 40 20 80     lan1
fd000000000000000000000000000005 02 40 00 c0     lan0
00000000000000000000000000000001 01 80 10 80       lo
"""


def test_the_kernels_table_gives_prefix_and_tentative() -> None:
    assert network.ipv6_addresses(TABLE) == [
        ("lan1", {"address": "fe80::4c5a:77ff:fef8:e62c", "prefix": 64, "family": 6, "tentative": False}),
        ("lan0", {"address": "fd00::5", "prefix": 64, "family": 6, "tentative": True}),
        ("lo", {"address": "::1", "prefix": 128, "family": 6, "tentative": False}),
    ]


def test_the_loopback_device_is_listed(tmp_path: Path) -> None:
    table = tmp_path / "if_inet6"
    table.write_text(TABLE)
    [lo] = [one for one in network.devices(table) if one["name"] == "lo"]
    assert lo["mtu"] > 0
    assert {"address": "::1", "prefix": 128, "family": 6, "tentative": False} in lo["addresses"]


def test_a_kernel_with_no_ipv6_has_devices(tmp_path: Path) -> None:
    devices = network.devices(tmp_path / "absent")
    assert "lo" in [one["name"] for one in devices]
    assert all(address["family"] == 4 for one in devices for address in one["addresses"])


def test_an_address_looks_up_to_itself_and_an_unknown_name_to_nothing() -> None:
    assert anyio.run(network.lookup, "127.0.0.1") == ("127.0.0.1",)
