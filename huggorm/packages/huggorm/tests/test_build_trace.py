"""`parse_build_trace_value`: a binary cache's build-trace file, read as Nix reads it."""

import base64
import json

import pytest

from huggorm_bindings import Signature, StorePath, parse_build_trace_value
from huggorm_bindings.errors import JSONError, NixError
from huggorm_dsl.declare import NIX_2_35

OUT = "7rjjfrn5w3z1kb2v9v0ilxmvmb2n5k1y-hello-2.12.1"
SIG = bytes(range(64))


def test_a_value_names_its_path_and_signatures() -> None:
    text = json.dumps({"outPath": OUT, "signatures": [f"k:{base64.b64encode(SIG).decode()}"]})
    value = parse_build_trace_value(text)
    assert value.out_path() == StorePath(OUT)
    assert value.signatures() == [Signature("k", SIG)]


def test_signatures_are_optional() -> None:
    assert parse_build_trace_value(json.dumps({"outPath": OUT})).signatures() == []


@pytest.mark.skipif(not NIX_2_35, reason="2.34 reads a signature as a string only")
def test_a_signature_may_be_an_object() -> None:
    text = json.dumps({"outPath": OUT, "signatures": [{"keyName": "k", "sig": base64.b64encode(SIG).decode()}]})
    assert parse_build_trace_value(text).signatures() == [Signature("k", SIG)]


def test_a_missing_path_is_refused_in_nix_words() -> None:
    with pytest.raises(NixError, match="outPath"):
        parse_build_trace_value("{}")


def test_text_that_is_no_json_is_a_json_error() -> None:
    with pytest.raises(JSONError, match="parse_error"):
        parse_build_trace_value("{")
