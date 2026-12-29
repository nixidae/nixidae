"""Values of the daemon protocol, read as a daemon reads them from a client."""

import struct

import pytest
from nixversion import NO_KEY_NAME, WIRE_PATH_QUOTE

from huggorm_bindings import (
    BuildMode,
    GCAction,
    Source,
    Store,
    StorePath,
    Verbosity,
    derivation_name_from_path,
    read_bool,
    read_int,
    read_string,
)
from huggorm_bindings.errors import NixError
from huggorm_dsl.declare import NIX_2_35, NIX_2_36

PATH = "/nix/store/" + "a" * 32 + "-x"
REF = "/nix/store/" + "b" * 32 + "-y"
DRV = "/nix/store/" + "c" * 32 + "-z.drv"
NAR_HASH = "0" * 63 + "1"
V38 = (1 << 8) | 38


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
        Store("dummy://").read_path_info_wire(Give(data), V38, [])


def test_derived_paths_read_as_the_daemon_reads_them() -> None:
    store = Store("dummy://")
    source = Give(number(2) + string(PATH) + string(DRV + "!out,dev") + b"after")
    paths = store.read_derived_paths_wire(source, V38, [])
    assert [store.print_derived_path(p) for p in paths] == [PATH, DRV + "^dev,out"]
    assert source.data == b"after"


def test_a_derived_path_is_refused_in_nix_words() -> None:
    with pytest.raises(NixError, match="not in the Nix store"):
        Store("dummy://").read_derived_paths_wire(Give(number(1) + string("/elsewhere/x")), V38, [])


@pytest.mark.parametrize(("number_", "mode"), [(0, BuildMode.NORMAL), (1, BuildMode.REPAIR), (2, BuildMode.CHECK)])
def test_a_build_mode_reads_as_the_daemon_reads_it(number_: int, mode: BuildMode) -> None:
    source = Give(number(number_) + b"after")
    assert Store("dummy://").read_build_mode_wire(source, V38, []) == mode
    assert source.data == b"after"


@pytest.mark.parametrize(
    ("number_", "words"),
    [(3, "^error: Invalid build mode$"), (256, "^error: serialised integer 256 is too large for type 'h'$")],
)
def test_a_build_mode_is_refused_in_nix_words(number_: int, words: str) -> None:
    with pytest.raises(NixError, match=words):
        Store("dummy://").read_build_mode_wire(Give(number(number_)), V38, [])


@pytest.mark.parametrize(("number_", "action"), [(0, GCAction.RETURN_LIVE), (3, GCAction.DELETE_SPECIFIC)])
def test_a_gc_action_reads_as_the_daemon_reads_it(number_: int, action: GCAction) -> None:
    source = Give(number(number_) + b"after")
    assert Store("dummy://").read_gc_action_wire(source, V38, []) == action
    assert source.data == b"after"


@pytest.mark.parametrize(
    ("number_", "words"),
    [(4, "^error: Invalid GC action$"), (1 << 32, "^error: serialised integer 4294967296 is too large for type 'j'$")],
)
def test_a_gc_action_is_refused_in_nix_words(number_: int, words: str) -> None:
    with pytest.raises(NixError, match=words):
        Store("dummy://").read_gc_action_wire(Give(number(number_)), V38, [])


def test_store_paths_read_as_a_set() -> None:
    source = Give(number(3) + string(REF) + string(PATH) + string(REF) + b"after")
    store = Store("dummy://")
    paths = store.read_store_paths_wire(source, V38, [])
    assert [store.print_store_path(p) for p in paths] == [PATH, REF]
    assert source.data == b"after"


def test_a_store_path_in_a_set_is_refused_in_nix_words() -> None:
    with pytest.raises(
        NixError, match=rf"^error: path {WIRE_PATH_QUOTE}/other/x{WIRE_PATH_QUOTE} is not in the Nix store$"
    ):
        Store("dummy://").read_store_paths_wire(Give(number(1) + string("/other/x")), V38, [])


def test_a_string_reads_as_bytes() -> None:
    source = Give(number(3) + b"\xff\x00a" + b"\0" * 5 + b"after")
    assert read_string(source) == b"\xff\x00a"
    assert source.data == b"after"


def test_a_string_with_padding_that_is_not_zero_is_refused() -> None:
    with pytest.raises(NixError, match=r"^error: non-zero padding$"):
        read_string(Give(number(1) + b"a" + b"\0" * 6 + b"x"))


@pytest.mark.parametrize(("number_", "flag"), [(0, False), (1, True)])
def test_a_flag_reads_as_the_daemon_reads_it(number_: int, flag: bool) -> None:
    source = Give(number(number_) + b"after")
    assert read_bool(source) is flag
    assert source.data == b"after"


def test_a_flag_above_one_is_refused_in_nix_words() -> None:
    with pytest.raises(NixError, match=r"^error: serialised integer 2 is too large for type 'b'$"):
        read_bool(Give(number(2)))


def test_an_int_reads_as_the_daemon_reads_it() -> None:
    source = Give(number((1 << 32) - 1) + b"after")
    assert read_int(source) == (1 << 32) - 1
    assert source.data == b"after"


def test_an_int_above_32_bits_is_refused_in_nix_words() -> None:
    with pytest.raises(NixError, match=r"^error: serialised integer 4294967296 is too large for type 'j'$"):
        read_int(Give(number(1 << 32)))


def test_a_store_path_reads_as_the_daemon_reads_it() -> None:
    source = Give(string(PATH) + b"after")
    store = Store("dummy://")
    assert store.print_store_path(store.read_store_path_wire(source, V38, [])) == PATH
    assert source.data == b"after"


def test_a_store_path_is_refused_in_nix_words() -> None:
    with pytest.raises(
        NixError, match=rf"^error: path {WIRE_PATH_QUOTE}/other/x{WIRE_PATH_QUOTE} is not in the Nix store$"
    ):
        Store("dummy://").read_store_path_wire(Give(string("/other/x")), V38, [])


def test_signatures_read_as_a_set() -> None:
    later, earlier = "m:" + "A" * 88, "k:" + "A" * 88
    source = Give(number(3) + string(later) + string(earlier) + string(later) + b"after")
    sigs = Store("dummy://").read_signatures_wire(source, V38, [])
    assert [sig.key_name() for sig in sigs] == ["k", "m"]
    assert source.data == b"after"


def test_a_signature_is_refused_in_nix_words() -> None:
    with pytest.raises(NixError, match=NO_KEY_NAME):
        Store("dummy://").read_signatures_wire(Give(number(1) + string("nocolon")), V38, [])


CA = "fixed:r:sha256:" + "1" * 52


def test_a_path_ca_map_reads_as_the_daemon_reads_it() -> None:
    """A path sent twice keeps the content address sent last, and an
    empty one is none (nixidae/nixidae#1709)."""
    path, ref = StorePath(PATH.removeprefix("/nix/store/")), StorePath(REF.removeprefix("/nix/store/"))
    data = string(PATH) + string(CA) + string(REF) + string("") + string(PATH) + string("")
    source = Give(number(3) + data + b"after")
    assert Store("dummy://").read_store_path_ca_map_wire(source, V38, []) == {path: None, ref: None}
    assert source.data == b"after"
    once = Store("dummy://").read_store_path_ca_map_wire(Give(number(1) + string(REF) + string(CA)), V38, [])
    assert [(k, v.render()) for k, v in once.items() if v is not None] == [(ref, CA)]


def test_a_path_ca_map_is_refused_in_nix_words() -> None:
    with pytest.raises(NixError, match="not a content address because"):
        Store("dummy://").read_store_path_ca_map_wire(Give(number(1) + string(PATH) + string("nonsense")), V38, [])


def test_a_derivation_is_named_after_its_path() -> None:
    assert derivation_name_from_path(StorePath(DRV.removeprefix("/nix/store/"))) == "z"


def test_a_path_that_names_no_derivation_has_no_derivation_name() -> None:
    with pytest.raises(NixError, match="is not a valid derivation path"):
        derivation_name_from_path(StorePath(PATH.removeprefix("/nix/store/")))


SIG = "k:" + "A" * 88
WITH_PATH = ["realisation-with-path-not-hash"]

if NIX_2_35:

    def test_a_drv_output_reads_as_the_daemon_reads_it() -> None:
        source = Give(string(DRV) + string("out") + b"after")
        key = Store("dummy://").read_drv_output_wire(source, V38, WITH_PATH)
        assert (key.drv_path().to_string(), key.output_name()) == (DRV.removeprefix("/nix/store/"), "out")
        assert source.data == b"after"

    def test_a_realisation_reads_as_the_daemon_reads_it() -> None:
        source = Give(string(DRV) + string("out") + string(PATH) + number(2) + string(SIG) + string(SIG) + b"after")
        realisation = Store("dummy://").read_realisation_wire(source, V38, WITH_PATH)
        key = realisation.id()
        assert (key.drv_path().to_string(), key.output_name()) == (DRV.removeprefix("/nix/store/"), "out")
        assert realisation.out_path().to_string() == PATH.removeprefix("/nix/store/")
        assert [sig.key_name() for sig in realisation.signatures()] == ["k"]
        assert source.data == b"after"

    @pytest.mark.parametrize("read", ["read_drv_output_wire", "read_realisation_wire"])
    def test_a_realisation_without_the_feature_is_refused_in_nix_words(read: str) -> None:
        with pytest.raises(NixError, match="missing the 'realisation-with-path-not-hash' protocol feature"):
            getattr(Store("dummy://"), read)(Give(string(DRV) + string("out")), V38, [])

else:
    HASH = "sha256:" + "ab" * 32

    def test_a_drv_output_reads_as_the_daemon_reads_it() -> None:
        source = Give(string(HASH + "!out") + b"after")
        assert Store("dummy://").read_drv_output_wire(source, V38, []).to_string() == HASH + "!out"
        assert source.data == b"after"

    def test_a_realisation_reads_as_the_daemon_reads_it() -> None:
        text = f'{{"id": "{HASH}!out", "outPath": "{PATH.removeprefix("/nix/store/")}", "signatures": ["{SIG}"]}}'
        source = Give(string(text) + b"after")
        realisation = Store("dummy://").read_realisation_wire(source, V38, [])
        assert realisation.id().to_string() == HASH + "!out"
        assert [sig.key_name() for sig in realisation.signatures()] == ["k"]
        assert source.data == b"after"


if NIX_2_36:

    @pytest.mark.parametrize(
        ("number_", "level"),
        [(0, Verbosity.ERROR), (7, Verbosity.VOMIT), (8, Verbosity.VOMIT), ((1 << 32) - 1, Verbosity.VOMIT)],
    )
    def test_a_verbosity_reads_as_the_daemon_reads_it(number_: int, level: Verbosity) -> None:
        source = Give(number(number_) + b"after")
        assert Store("dummy://").read_verbosity_wire(source, V38, []) == level
        assert source.data == b"after"

    def test_a_verbosity_above_32_bits_is_refused_in_nix_words() -> None:
        with pytest.raises(NixError, match=r"^error: serialised integer 4294967296 is too large for type 'j'$"):
            Store("dummy://").read_verbosity_wire(Give(number(1 << 32)), V38, [])
