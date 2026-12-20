"""A realise in a build store leaves the outputs there.

`realise_json` goes through `EvalState::realiseContext`, Nix's
import-from-derivation path, which copies every output's closure back
to the eval store. `ekn kubeapply` read sg1's objects that way and
pulled ~22 GB to the machine that only applies them (nixidae/nixidae#1755).
`to_json_with_outputs_built` builds where `nix build --eval-store` builds and copies
nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import subprocess
from typing import Any

import pytest

DRV = 'derivation { name = "built-elsewhere"; system = builtins.currentSystem; builder = "/nonexistent"; }'


def _nar_of_a_file(content: bytes) -> bytes:
    def s(data: bytes) -> bytes:
        return len(data).to_bytes(8, "little") + data + b"\0" * (-len(data) % 8)

    return b"".join(s(x) for x in (b"nix-archive-1", b"(", b"type", b"regular", b"contents", content, b")"))


def _register(root: pathlib.Path, path: str, content: bytes) -> None:
    """*path* valid in the store at *root*, as if a build had made it: the gate's sandbox runs no builder."""
    (root / path.lstrip("/")).parent.mkdir(parents=True, exist_ok=True)
    (root / path.lstrip("/")).write_bytes(content)
    nar = _nar_of_a_file(content)
    nix = pathlib.Path(os.environ["HUGGORM_ORACLE_NIX"])
    subprocess.run(
        [str(nix.with_name("nix-store")), "--store", f"local?root={root}", "--register-validity", "--hash-given"],
        input=f"{path}\nsha256:{hashlib.sha256(nar).hexdigest()}\n{len(nar)}\n\n0\n".encode(),
        check=True,
        env={**os.environ, "NIX_CONF_DIR": str(root), "NIX_USER_CONF_FILES": ""},
    )


@pytest.fixture
def split(tmp_path: pathlib.Path) -> tuple[Any, Any, Any, str]:
    """An eval store, a build store holding the derivation's output, the state over both, and the output."""
    from huggorm_bindings import EvalState, Store

    evals, builds = tmp_path / "evals", tmp_path / "builds"
    evals.mkdir()
    # The registered output carries no signature, and the copy back checks one.
    eval_store = Store(f"local?root={evals}&require-sigs=false")
    probe = EvalState(eval_store)
    out = probe.eval_expr(f"({DRV}).outPath").string_value()
    _register(builds, out, b"built\n")
    build_store = Store(f"local?root={builds}")
    return EvalState(eval_store, None, build_store), eval_store, build_store, out


def _valid(store: Any, path: str) -> bool:
    return bool(store.is_valid_path(store.to_store_path(path).path()))


def test_building_in_a_build_store_copies_no_output_back(split: tuple[Any, Any, Any, str]) -> None:
    state, eval_store, build_store, out = split

    answer = json.loads(state.eval_expr(f'{{ a = [ "${{{DRV}}}/x" ]; }}').to_json_with_outputs_built())

    assert answer == {"a": [f"{out}/x"]}
    assert _valid(build_store, out)
    assert not _valid(eval_store, out), "the output was copied back to the eval store"


def test_realising_copies_the_output_back(split: tuple[Any, Any, Any, str]) -> None:
    """The import-from-derivation path, kept for a caller that reads the output here."""
    state, eval_store, _, out = split

    state.eval_expr(f'"${{{DRV}}}"').realise_json()

    assert _valid(eval_store, out)


MANY = 200


def _many(nonce: str) -> str:
    return (
        f'builtins.genList (i: "${{derivation {{ name = "fresh-{nonce}-${{toString i}}"; '
        f'system = builtins.currentSystem; builder = "/nonexistent"; }}}}") {MANY}'
    )


def test_the_derivations_the_evaluation_writes_are_in_the_eval_store_before_the_build(
    tmp_path: pathlib.Path,
) -> None:
    """Determinate Nix writes each `.drv` from a worker thread. The build
    reads the `.drv` files from the eval store, so it must wait for those
    writes: without the wait, a deploy failed with "path '...drv' is not
    valid", and a rerun passed (nixidae/nixidae#1966)."""
    from huggorm_bindings import EvalState, Store

    evals, builds, probes = tmp_path / "evals", tmp_path / "builds", tmp_path / "probes"
    evals.mkdir()
    # The outputs, from a store the build never reads: the eval store gets
    # its `.drv` files from the evaluation under test alone.
    outs = json.loads(EvalState(Store(f"local?root={probes}")).eval_expr(_many(tmp_path.name)).to_json())
    for out in outs:
        _register(builds, out, b"built\n")
    state = EvalState(Store(f"local?root={evals}"), None, Store(f"local?root={builds}"))

    assert json.loads(state.eval_expr(_many(tmp_path.name)).to_json_with_outputs_built()) == outs


def test_without_a_build_store_it_builds_in_the_eval_store(tmp_path: pathlib.Path) -> None:
    from huggorm_bindings import EvalState, Store

    store = Store(f"local?root={tmp_path}")
    out = EvalState(store).eval_expr(f"({DRV}).outPath").string_value()
    _register(tmp_path, out, b"built\n")

    assert json.loads(EvalState(store).eval_expr(f'"${{{DRV}}}"').to_json_with_outputs_built()) == out
