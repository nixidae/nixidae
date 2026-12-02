"""`parse_machines`: the `builders` setting, read as `Machine::parseConfig` reads it."""

import pathlib

import pytest

from huggorm_bindings import parse_machines
from huggorm_bindings.errors import NixError

KEY = "c3NoLWVkMjU1MTkgQUFBQQ=="


def test_a_line_names_every_column() -> None:
    (machine,) = parse_machines(["x86_64-linux"], f"host aarch64-linux,i686-linux /key 4 2.5 kvm,big big {KEY}")
    assert machine.store_uri() == "ssh://host"
    assert sorted(machine.system_types()) == ["aarch64-linux", "i686-linux"]
    assert machine.ssh_key() == "/key"
    assert machine.max_jobs() == 4
    assert machine.speed_factor() == 2.5
    assert sorted(machine.supported_features()) == ["big", "kvm"]
    assert machine.mandatory_features() == ["big"]
    assert machine.ssh_public_host_key() == KEY


def test_a_dash_or_a_missing_column_is_the_default() -> None:
    (machine,) = parse_machines(["x86_64-linux"], "ssh-ng://host - - - 0")
    assert machine.system_types() == ["x86_64-linux"]
    assert machine.ssh_key() is None
    assert machine.max_jobs() == 1
    assert machine.speed_factor() == 1.0


def test_the_complete_reference_carries_the_columns() -> None:
    (machine,) = parse_machines([], f"ssh-ng://host - /key - - kvm - {KEY}")
    params = machine.complete_store_reference().params()
    assert params["ssh-key"] == "/key"
    assert params["base64-ssh-public-host-key"] == KEY
    assert params["system-features"] == "kvm"


def test_comments_separators_and_files_name_machines(tmp_path: pathlib.Path) -> None:
    listed = tmp_path / "machines"
    listed.write_text("c\n")
    machines = parse_machines([], f"a # b\n b ; @{listed}\n@{tmp_path}/absent")
    assert [m.store_uri() for m in machines] == ["ssh://a", "ssh://b", "ssh://c"]


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("host - - x", "unsigned int"),
        ("host - - - x", "float"),
        ("host - - - -1", "speed factor"),
        ("host - - - - - - !", "Base64"),
    ],
)
def test_a_line_nix_refuses_is_refused_in_its_words(line: str, words: str) -> None:
    with pytest.raises(NixError, match=words):
        parse_machines([], line)
