"""A dynamic derivation's `.drv` that only the build store holds resolves, and the eval store roots it.

The `.drv` a planner produces is a build output. With a separate build store,
Nix's client read it from the eval store only and rooted it nowhere
(`outputs-query.cc:91`, `:163`, `:204`), where `DerivationTrampolineGoal`
roots it and reads either store. An `ekn` apply on dynhetz failed with
`store path '…-dynatron.drv' does not exist` after a collection of the eval
store deleted it (nixidae/nixidae#1837, Lillecarl/nix#422).

The produced `.drv` is a fixed-output derivation, so a flat copy makes its
output valid without a build; a realisation in the build store says the
planner produced it.
"""

from __future__ import annotations

import pathlib
from collections.abc import Iterator

import pytest

from huggorm_bindings import DrvOutput, EvalState, Realisation, Store, get_setting, set_setting
from huggorm_dsl.declare import NIX_2_35

SYSTEM = "x86_64-linux"


@pytest.fixture
def dynamic_derivations() -> Iterator[None]:
    """`builtins.outputOf` needs both features. The setting belongs to the process."""
    before = get_setting("experimental-features") or ""
    set_setting("extra-experimental-features", "ca-derivations dynamic-derivations")
    try:
        yield
    finally:
        set_setting("experimental-features", before)


def _fod(file: pathlib.Path) -> str:
    return (
        f'derivation {{ name = "produced"; system = "{SYSTEM}"; builder = "/bin/false";'
        f' outputHashMode = "flat"; outputHashAlgo = "sha256"; outputHash = builtins.hashFile "sha256" {file}; }}'
    )


PLANNER = (
    f'derivation {{ name = "produced.drv"; system = "{SYSTEM}"; builder = "/bin/false";'
    ' __contentAddressed = true; outputHashMode = "text"; outputHashAlgo = "sha256"; }'
)


def _temp_roots(state_dir: pathlib.Path) -> bytes:
    return b"".join(path.read_bytes() for path in (state_dir / "temproots").iterdir())


@pytest.mark.usefixtures("dynamic_derivations")
def test_a_produced_derivation_resolves_from_the_build_store(tmp_path: pathlib.Path) -> None:
    if not NIX_2_35:
        pytest.skip("2.34 resolves in misc.cc and store-api.cc, and huggorm patches neither")
    file = tmp_path / "file"
    file.write_text("held\n")
    build = Store(f"local?root={tmp_path / 'build'}")
    eval_store = Store(f"local?root={tmp_path / 'eval'}")

    on_build = EvalState(build)
    produced = on_build.eval_expr(f"({_fod(file)}).drvPath", str(tmp_path)).string_value()
    on_build.eval_expr(
        f'"${{builtins.path {{ path = {file}; name = "produced"; recursive = false; }}}}"', str(tmp_path)
    )

    # The build store built the planner, so it holds the planner's `.drv` too.
    on_build.eval_expr(f"({PLANNER}).drvPath", str(tmp_path))
    state = EvalState(eval_store, build_store=build)
    planner = state.eval_expr(f"({PLANNER}).drvPath", str(tmp_path)).string_value()
    build.register_drv_output(
        Realisation(DrvOutput(build.parse_store_path(planner), "out"), build.parse_store_path(produced)), False
    )
    assert not eval_store.is_valid_path(eval_store.parse_store_path(produced)), "only the build store holds it"

    read = state.eval_expr(f'builtins.readFile (builtins.outputOf ({PLANNER}).outPath "out")', str(tmp_path))

    assert read.string_value() == "held\n"
    assert produced.encode() in _temp_roots(tmp_path / "eval" / "nix" / "var" / "nix"), "the eval store roots it"
