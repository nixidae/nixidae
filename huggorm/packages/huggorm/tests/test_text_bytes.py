"""Text Nix holds as bytes crosses as a `str`, with `surrogateescape` (nixidae/nixidae#1711).

`cpp/strings.hpp` casts every `std::string` and `std::string_view` this way, and the msgpack wire packs it the same
way. A byte that is no UTF-8 reads as a lone surrogate, `\\x80` as `\\udc80`, and goes back in as that byte. A lone
surrogate that no escape made has no byte, and is refused.
"""

import struct
from typing import Any

import pytest

import huggorm
from huggorm_bindings import Source, Store, parse_store_reference


def number(n: int) -> bytes:
    return struct.pack("<Q", n)


def string(data: bytes) -> bytes:
    return number(len(data)) + data + b"\0" * (-len(data) % 8)


def derivation(env: dict[bytes, bytes]) -> bytes:
    """A derivation as a `BuildDerivation` request carries it: one deferred output, and `env`."""
    pairs = b"".join(string(key) + string(value) for key, value in env.items())
    head = number(1) + string(b"out") + string(b"") * 3 + number(0)
    return head + string(b"x86_64-linux") + string(b"/bin/sh") + number(0) + number(len(env)) + pairs


class Give(Source):
    def __init__(self, data: bytes) -> None:
        super().__init__()
        self.data = data

    def read(self, n: int) -> bytes:
        out, self.data = self.data[:n], self.data[n:]
        return out


def test_a_query_parameter_of_a_byte_that_is_no_text_reads() -> None:
    """The issue's own case: `decodeQuery` gives the byte `\\xff`."""
    assert parse_store_reference("unix://?a=%ff").params() == {"a": "\udcff"}


def test_an_environment_key_of_such_a_byte_reads() -> None:
    drv = Store("dummy://").read_derivation_wire(Give(derivation({b"\x80PATH": b"/bin\xff"})), "x")
    assert drv.env() == {"\udc80PATH": "/bin\udcff"}


def test_a_str_holding_such_a_byte_goes_in_as_that_byte() -> None:
    """A `std::string` parameter, a setting's value, and a `std::string_view` one, a derivation's name."""
    hook = huggorm.get_setting("pre-build-hook")
    assert hook is not None
    huggorm.set_setting("pre-build-hook", "/bin/\udcff")
    try:
        assert huggorm.get_setting("pre-build-hook") == "/bin/\udcff"
    finally:
        huggorm.set_setting("pre-build-hook", hook)
    drv = Store("dummy://").read_derivation_wire(Give(derivation({})), "x\udc80")
    assert drv.name() == "x\udc80"


def test_a_lone_surrogate_no_escape_made_is_refused() -> None:
    with pytest.raises(TypeError):
        parse_store_reference("unix://?a=\ud800")


async def test_the_wire_carries_such_a_byte(client: Any) -> None:
    ref = await client.call_function("parse_store_reference", "unix://?a=%ff")
    assert await ref.params() == {"a": "\udcff"}
