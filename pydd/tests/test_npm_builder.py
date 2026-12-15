"""The builder script of an npm node, on trees that its scripts and the lock leave behind."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydd.node.scripts.package import place, remove_nested, unpack

if TYPE_CHECKING:
    from pathlib import Path


def test_a_nested_package_inside_another_nested_one_is_removed(tmp_path: Path) -> None:
    # `Lock.nested` sorts parents first, so the child is gone with its parent.
    nested = ["p/node_modules/x", "p/node_modules/x/node_modules/y", "p/node_modules/z"]
    for path in nested:
        (tmp_path / path).mkdir(parents=True)
    remove_nested(tmp_path, nested)
    assert not (tmp_path / "p/node_modules/x").exists()
    assert not (tmp_path / "p/node_modules/z").exists()


def test_a_link_replaces_a_directory_that_a_script_made(tmp_path: Path) -> None:
    (tmp_path / "node_modules/.bin/tool").mkdir(parents=True)
    place(tmp_path, {}, {"node_modules/.bin/tool": "../tool/cli.js"})
    assert (tmp_path / "node_modules/.bin/tool").readlink().as_posix() == "../tool/cli.js"


def test_a_directory_source_unpacks_over_its_nested_packages(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "package.json").write_text("{}")
    destination = tmp_path / "tree/node_modules/p"
    (destination / "node_modules/q").mkdir(parents=True)
    unpack(str(source), destination)
    assert (destination / "package.json").read_text() == "{}"
    assert (destination / "node_modules/q").is_dir()
