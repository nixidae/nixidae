"""`ContentAddress::parse`, the inverse of `ContentAddress.render`."""

import hashlib

import pytest

from huggorm_bindings import ContentAddress, ContentAddressMethod, Hash, HashAlgorithm, parse_content_address
from huggorm_bindings.errors import NixError

SHA256 = Hash(HashAlgorithm.SHA256, hashlib.sha256(b"hello\n").digest())


@pytest.mark.parametrize("method", [ContentAddressMethod.TEXT, ContentAddressMethod.FLAT, ContentAddressMethod.NAR])
def test_a_rendering_parses_back(method: ContentAddressMethod) -> None:
    address = ContentAddress(method, SHA256)
    assert parse_content_address(address.render()) == address


def test_the_hash_may_be_base16() -> None:
    assert parse_content_address(f"fixed:r:sha256:{SHA256.digest().hex()}").hash() == SHA256


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("sha256", "is not in the form"),
        ("nar:sha256:x", "is unrecognized"),
        ("fixed:sha256", "must be in form"),
        ("fixed:sha7:x", "unknown hash algorithm"),
        (f"text:sha256-{SHA256.digest().hex()}", "must be in form"),
        ("text:sha256:x", "wrong length"),
    ],
)
def test_text_that_is_no_content_address_is_refused(text: str, words: str) -> None:
    with pytest.raises(NixError, match=words):
        parse_content_address(text)
