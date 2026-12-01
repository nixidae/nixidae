"""Values of the daemon protocol, read as a daemon reads them from a client."""

import struct

import pytest

from huggorm_bindings import Source, Store
from huggorm_bindings.errors import NixError

PATH = "/nix/store/" + "a" * 32 + "-x"
REF = "/nix/store/" + "b" * 32 + "-y"
NAR_HASH = "0" * 63 + "1"


def number(n: int) -> bytes:
    return struct.pack("<Q", n)


def string(text: str) -> bytes:
    data = text.encode()
    return number(len(data)) + data + b"\0" * (-len(data) % 8)


def path_info(*, newer: bool) -> bytes:
    """`PATH` with one reference, a size of 7 and, from 1.16, a signature and a content address."""
    data = string(PATH) + string("") + string(NAR_HASH) + number(1) + string(REF) + number(5) + number(7)
    if newer:
        data += number(1) + number(1) + string("k:" + "A" * 88) + string("")
    return data


class Give(Source):
    def __init__(self, data: bytes) -> None:
        super().__init__()
        self.data = data

    def read(self, n: int) -> bytes:
        out, self.data = self.data[:n], self.data[n:]
        return out


@pytest.mark.parametrize(("version", "newer"), [((1 << 8) | 38, True), ((1 << 8) | 15, False)])
def test_a_path_info_reads_as_the_daemon_reads_it(version: int, newer: bool) -> None:
    source = Give(path_info(newer=newer) + b"after")
    info = Store("dummy://").read_path_info_wire(source, version, [])
    assert info.path().to_string() == PATH.removeprefix("/nix/store/")
    assert info.nar_hash().base16() == NAR_HASH
    assert [ref.to_string() for ref in info.references()] == [REF.removeprefix("/nix/store/")]
    assert (info.registration_time(), info.nar_size(), info.ultimate()) == (5, 7, newer)
    assert [sig.key_name() for sig in info.sigs()] == (["k"] if newer else [])
    assert source.data == b"after"


def test_a_path_info_is_refused_in_nix_words() -> None:
    data = path_info(newer=True).replace(string(NAR_HASH), string("nope"))
    with pytest.raises(NixError, match="nope"):
        Store("dummy://").read_path_info_wire(Give(data), (1 << 8) | 38, [])
