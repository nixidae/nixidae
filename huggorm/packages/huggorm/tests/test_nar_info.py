"""A `.narinfo`, as a binary cache serves it, read by `Store.parse_nar_info`."""

import hashlib
import pathlib
from typing import Any

import pytest
from nixversion import compression

from huggorm_bindings import Hash, HashAlgorithm, HashFormat, NarInfo, Store
from huggorm_bindings.errors import NixError
from huggorm_generated import AsyncStore

PATH = "/nix/store/" + "a" * 32 + "-hello"
REF = "b" * 32 + "-dep"
NAR = Hash(HashAlgorithm.SHA256, hashlib.sha256(b"nar").digest())
FILE = Hash(HashAlgorithm.SHA256, hashlib.sha256(b"file").digest())
TEXT = (
    f"StorePath: {PATH}\n"
    f"URL: nar/{FILE.render(HashFormat.NIX32)}.nar.xz\n"
    "Compression: xz\n"
    f"FileHash: {FILE.to_string()}\n"
    "FileSize: 12\n"
    f"NarHash: {NAR.to_string()}\n"
    "NarSize: 34\n"
    f"References: {REF}\n"
    "Deriver: unknown-deriver\n"
)


@pytest.fixture
def store(tmp_path: pathlib.Path) -> Store:
    return Store(str(tmp_path))


def test_each_field_reads_as_written(store: Store) -> None:
    info = store.parse_nar_info(TEXT, "x.narinfo")
    assert (info.url(), info.file_hash(), info.file_size()) == (f"nar/{FILE.render(HashFormat.NIX32)}.nar.xz", FILE, 12)
    assert info.compression() == compression("xz")
    path_info = info.path_info()
    assert (store.print_store_path(path_info.path()), path_info.nar_hash(), path_info.nar_size()) == (PATH, NAR, 34)
    assert [p.to_string() for p in path_info.references()] == [REF]
    assert path_info.deriver() is None


def test_no_compression_means_bzip2(store: Store) -> None:
    info = store.parse_nar_info(TEXT.replace("Compression: xz\n", ""), "x.narinfo")
    assert info.compression() == compression("bzip2")


@pytest.mark.parametrize(
    ("text", "words"),
    [
        (TEXT.replace("NarSize: 34\n", ""), "NarSize missing or zero"),
        (TEXT.replace("StorePath", "Path"), "StorePath missing"),
        (TEXT + "Deriver", "expecting ':'"),
        (TEXT.replace("FileSize: 12", "FileSize: x"), "invalid FileSize"),
    ],
)
def test_a_corrupt_file_is_refused_naming_where_it_came_from(store: Store, text: str, words: str) -> None:
    with pytest.raises(NixError, match=f"NAR info file 'x.narinfo' is corrupt: {words}"):
        store.parse_nar_info(text, "x.narinfo")


def test_a_nar_info_is_a_value_that_is_never_built() -> None:
    with pytest.raises(TypeError):
        NarInfo()


async def test_the_nar_info_crosses_the_socket(client: Any, tmp_path: pathlib.Path) -> None:
    store = await client.acquire(AsyncStore, str(tmp_path))
    info = await store.parse_nar_info(TEXT, "x.narinfo")
    assert (info.file_size(), info.file_hash(), info.path_info().nar_size()) == (12, FILE, 34)
