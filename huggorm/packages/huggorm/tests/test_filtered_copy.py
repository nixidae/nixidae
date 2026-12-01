"""A filtered source the store holds is not added again (nixidae/nixidae#1763).

Nix caches no copy of a filtered source, so each evaluation adds the whole
tree again. sg1's render sent 453 MiB of valid paths to its daemon this way.
"""

from __future__ import annotations

import itertools
import pathlib
from typing import Any

from huggorm_bindings import EvalState, LayeredStore, LayeredStoreConfig, Store, register_store_implementation

_names = itertools.count()


class Counting(LayeredStore):
    """Counts each dump Nix adds, by name."""

    added: list[str]

    def add_to_store_from_dump(self, dump: Any, name: str, *args: Any, **kwargs: Any) -> Any:
        self.added.append(name)
        return super().add_to_store_from_dump(dump, name, *args, **kwargs)


def _counting(under: Store, added: list[str]) -> Store:
    def factory(config: LayeredStoreConfig) -> Counting:
        store = Counting(config, under)
        store.added = added
        return store

    name = f"filtered-copy-{next(_names)}"
    register_store_implementation(name, [name], factory)
    return Store(f"{name}://")


def _copy(store: Store, src: pathlib.Path, base: pathlib.Path) -> str:
    expr = f'"${{builtins.path {{ path = {src}; name = "src"; filter = _: _: true; }}}}"'
    return EvalState(store).eval_expr(expr, str(base)).string_value()


def test_a_filtered_source_the_store_holds_is_not_added_again(tmp_path: pathlib.Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a").write_text("a\n")
    added: list[str] = []
    store = _counting(Store("dummy://?read-only=false"), added)

    first = _copy(store, src, tmp_path)
    second = _copy(store, src, tmp_path)

    assert second == first
    assert added == ["src"], "the second evaluation found the copy valid and sent nothing"


def test_an_edited_filtered_source_is_added(tmp_path: pathlib.Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a").write_text("a\n")
    added: list[str] = []
    store = _counting(Store("dummy://?read-only=false"), added)

    first = _copy(store, src, tmp_path)
    (src / "a").write_text("b\n")
    second = _copy(store, src, tmp_path)

    assert second != first
    assert added == ["src", "src"]
