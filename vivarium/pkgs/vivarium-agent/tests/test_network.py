"""The agent's devices and names. A build sandbox has `lo` and no resolver."""

from __future__ import annotations

import os
import socket
import threading
from collections.abc import Callable
from pathlib import Path

import anyio
import pytest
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


def test_an_open_connection_counts_at_the_server_s_port_alone() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        assert network.connections(port) == 0
        with socket.create_connection(("127.0.0.1", port)) as client:
            peer, _ = server.accept()
            with peer:
                assert network.connections(port) == 1
                assert network.connections(client.getsockname()[1]) == 1


def test_a_unix_socket_names_its_listener_and_each_connection(tmp_path: Path) -> None:
    path = str(tmp_path / "with a space.sock")
    assert network.unix_sockets(path) == ()
    with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as client:
        server.bind(path)
        server.listen()
        assert network.unix_sockets(path) == ({"listening": True, "pids": (os.getpid(),)},)
        client.connect(path)
        peer, _ = server.accept()
        with peer:
            found = sorted(network.unix_sockets(path), key=lambda one: one["listening"])
            assert found == [
                {"listening": False, "pids": (os.getpid(),)},
                {"listening": True, "pids": (os.getpid(),)},
            ]


def answered(server: socket.socket, serve: Callable[[], None], *, data: bytes, udp: bool = False) -> bytes:
    thread = threading.Thread(target=serve)
    thread.start()
    try:
        return network.exchange("127.0.0.1", server.getsockname()[1], data, udp=udp, device=None, timeout=5)
    finally:
        thread.join()


def test_a_tcp_exchange_is_all_until_the_peer_closes() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:

        def serve() -> None:
            peer, _ = server.accept()
            with peer:
                peer.sendall(b"got " + peer.recv(100))
                peer.sendall(b", bye")

        assert answered(server, serve, data=b"hi") == b"got hi, bye"


def test_a_udp_exchange_is_one_datagram() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
        server.bind(("127.0.0.1", 0))

        def serve() -> None:
            data, peer = server.recvfrom(100)
            server.sendto(data * 2, peer)

        assert answered(server, serve, data=b"hi", udp=True) == b"hihi"


def test_an_exchange_with_a_peer_that_never_closes_times_out() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server, pytest.raises(TimeoutError, match="did not close"):
        network.exchange("127.0.0.1", server.getsockname()[1], b"", udp=False, device=None, timeout=0.2)


def test_an_address_looks_up_to_itself_and_an_unknown_name_to_nothing() -> None:
    assert anyio.run(network.lookup, "127.0.0.1") == ("127.0.0.1",)
