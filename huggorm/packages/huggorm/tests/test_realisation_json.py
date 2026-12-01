"""`parse_realisation` and 2.34's `parse_drv_output`: a keyed realisation, read as Nix reads it."""

import json

import pytest

from huggorm_bindings import StorePath, parse_hash, parse_realisation
from huggorm_bindings.errors import JSONError, NixError
from huggorm_dsl.declare import NIX_2_35

OUT = "7rjjfrn5w3z1kb2v9v0ilxmvmb2n5k1y-hello-2.12.1"
DRV = "g1w7hy3qg1w7hy3qg1w7hy3qg1w7hy3q-hello-2.12.1.drv"
SHA256 = "sha256:" + "ab" * 32

if NIX_2_35:

    def test_a_realisation_is_a_key_and_a_value() -> None:
        text = json.dumps({"key": {"drvPath": DRV, "outputName": "out"}, "value": {"outPath": OUT}})
        realisation = parse_realisation(text)
        assert realisation.id().drv_path() == StorePath(DRV)
        assert realisation.out_path() == StorePath(OUT)

else:
    # 2.34 keys a realisation by a hash. mypy.ini states the lane the tree
    # is checked against, so this block is not checked.
    from huggorm_bindings import parse_drv_output

    def test_a_2_34_realisation_names_its_key_and_path() -> None:
        realisation = parse_realisation(json.dumps({"id": f"{SHA256}!out", "outPath": OUT}))
        assert realisation.id().to_string() == f"{SHA256}!out"
        assert realisation.out_path() == StorePath(OUT)

    def test_a_2_34_key_reads_every_spelling_of_its_hash() -> None:
        drv_output = parse_drv_output(f"{parse_hash(SHA256).sri()}!a!b")
        assert drv_output.to_string() == f"{SHA256}!a!b"
        assert drv_output.output_name() == "a!b"

    @pytest.mark.parametrize(
        ("text", "words"),
        [("sha256:ab!out", "wrong length"), ("ab" * 32 + "!out", "does not include a type"), (SHA256, "output id")],
    )
    def test_a_2_34_key_nix_refuses_is_refused_in_its_words(text: str, words: str) -> None:
        with pytest.raises(NixError, match=words):
            parse_drv_output(text)


def test_a_missing_path_is_refused_in_nix_words() -> None:
    with pytest.raises(NixError, match="Expected JSON object to contain key"):
        parse_realisation("{}")


def test_text_that_is_no_json_is_a_json_error() -> None:
    with pytest.raises(JSONError, match="parse_error"):
        parse_realisation("{")
