"""An IFD whose output the eval store holds does not go to the build store (nixidae/nixidae#1755).

With a separate build store, `realiseContext` copied each IFD's .drv closure
to the build store, built there and copied the output back, every time.
sg1's render does that 203 times per deploy for outputs dynhetz holds: 16 s.

A fixed-output derivation's output path equals a flat copy of the same file,
so the tests make the output valid in the eval store without building.
"""

from __future__ import annotations

import itertools
import pathlib
from collections.abc import Iterator
from typing import Any

import pytest

from huggorm_bindings import (
    EvalState,
    LayeredStore,
    LayeredStoreConfig,
    Store,
    get_setting,
    register_store_implementation,
    set_setting,
)

_names = itertools.count()


class Counting(LayeredStore):
    """Counts each build it is asked for."""

    builds: list[int]

    def build_paths(self, targets: Any, *args: Any, **kwargs: Any) -> None:
        self.builds.append(len(targets))
        super().build_paths(targets, *args, **kwargs)

    def build_paths_with_results(self, targets: Any, *args: Any, **kwargs: Any) -> Any:
        self.builds.append(len(targets))
        return super().build_paths_with_results(targets, *args, **kwargs)


def _counting(under: Store, builds: list[int]) -> Store:
    def factory(config: LayeredStoreConfig) -> Counting:
        store = Counting(config, under)
        store.builds = builds
        return store

    name = f"ifd-eval-store-{next(_names)}"
    register_store_implementation(name, [name], factory)
    return Store(f"{name}://")


@pytest.fixture(params=[False, True], ids=["input-addressed", "ca-derivations"])
def ca_derivations(request: pytest.FixtureRequest) -> Iterator[None]:
    """sg1's evaluator runs with `ca-derivations` on. The setting belongs to the process."""
    before = get_setting("experimental-features") or ""
    if request.param:
        set_setting("extra-experimental-features", "ca-derivations")
    try:
        yield
    finally:
        set_setting("experimental-features", before)


def _state(tmp_path: pathlib.Path, builds: list[int]) -> EvalState:
    """An eval store and a counted build store; a dummy store refuses derivations."""
    build = _counting(Store(f"local?root={tmp_path / 'build'}"), builds)
    return EvalState(Store(f"local?root={tmp_path / 'eval'}"), build_store=build)


def _fod(file: pathlib.Path) -> str:
    return (
        f'derivation {{ name = "out"; system = "x86_64-linux"; builder = "/bin/false";'
        f' outputHashMode = "flat"; outputHashAlgo = "sha256"; outputHash = builtins.hashFile "sha256" {file}; }}'
    )


def _flat_copy(file: pathlib.Path) -> str:
    return f'builtins.path {{ path = {file}; name = "out"; recursive = false; }}'


@pytest.mark.usefixtures("ca_derivations")
def test_an_output_the_eval_store_holds_is_not_built(tmp_path: pathlib.Path) -> None:
    file = tmp_path / "file"
    file.write_text("held\n")
    builds: list[int] = []
    state = _state(tmp_path, builds)

    copied = state.eval_expr(f'"${{{_flat_copy(file)}}}"', str(tmp_path)).string_value()
    output = state.eval_expr(f'"${{{_fod(file)}}}"', str(tmp_path)).string_value()
    read = state.eval_expr(f"builtins.readFile ({_fod(file)})", str(tmp_path)).string_value()

    assert output == copied, "the fixture needs the output already valid in the eval store"
    assert read == "held\n"
    assert builds == [], "the eval store held the output, so the build store was not asked"


@pytest.mark.usefixtures("ca_derivations")
def test_an_output_the_eval_store_lacks_goes_to_the_build_store(tmp_path: pathlib.Path) -> None:
    file = tmp_path / "file"
    file.write_text("missing\n")
    builds: list[int] = []
    state = _state(tmp_path, builds)

    with pytest.raises(Exception):  # noqa: B017, PT011 -- the builder is /bin/false; the count is the point
        state.eval_expr(f"builtins.readFile ({_fod(file)})", str(tmp_path))

    assert builds == [1]
