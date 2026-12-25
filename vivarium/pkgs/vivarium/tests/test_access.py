from __future__ import annotations

import json
import os
from pathlib import Path

from vivarium import access
from vivarium_runner.forward import PortMap, Rule

ONE = access.guest(["127.0.0.2:4325"], [Rule(address="127.0.0.2", ports=(PortMap(4325, 4325), PortMap(16443, 6443)))])
DARK = access.guest([], [Rule(address="127.0.0.3", ports=(PortMap(8080, 8080),))])


def test_the_document_names_each_guest_and_where_the_rest_is(tmp_path: Path) -> None:
    written = json.loads(access.document({"one": ONE, "dark": DARK}, tmp_path))
    assert written["guests"]["one"] == {
        "ssh": "127.0.0.2:4325",
        "forwards": [
            {
                "address": "127.0.0.2",
                "ports": [{"host": 4325, "guest": 4325}, {"host": 16443, "guest": 6443}],
                "protocols": ["tcp"],
            }
        ],
    }
    assert written["guests"]["dark"] == {
        "ssh": None,
        "forwards": [{"address": "127.0.0.3", "ports": [{"host": 8080, "guest": 8080}], "protocols": ["tcp"]}],
    }
    assert written["ssh_config"] == str(tmp_path / "ssh_config")
    assert written["files"] == str(tmp_path / "access")


def test_ssh_config_has_a_host_only_for_a_guest_with_ssh() -> None:
    config = access.ssh_config({"one": ONE, "dark": DARK}, Path("/run/one/access/ssh_key"))
    assert config.splitlines()[:3] == ["Host one", "  HostName 127.0.0.2", "  Port 4325"]
    assert "dark" not in config
    assert '  IdentityFile "/run/one/access/ssh_key"' in config.splitlines()


def test_each_run_gets_its_own_private_key(tmp_path: Path) -> None:
    keys = []
    for name in ("one", "two"):
        where = tmp_path / name
        where.mkdir()
        keys.append(access.make_key(where))
        assert (where / access.KEY).stat().st_mode & 0o777 == 0o600
        assert (where / access.KEY).read_bytes().startswith(b"-----BEGIN OPENSSH PRIVATE KEY-----")
    assert all(key.startswith(b"ssh-ed25519 ") for key in keys)
    assert keys[0] != keys[1]


def test_the_access_directory_is_private(tmp_path: Path) -> None:
    """`access/` holds kubeconfigs and tokens, so it is the owner's alone: a
    world-readable `--out` must not expose them (nixidae/security#47). A
    permissive umask is forced, so the guard holds whatever the ambient umask
    is: a plain `mkdir` under umask 022 would leave the directory 0755."""
    old = os.umask(0o022)
    try:
        directory = access.write({"one": ONE}, tmp_path)
    finally:
        os.umask(old)
    assert directory.stat().st_mode & 0o777 == 0o700


def test_a_reused_out_loses_the_last_runs_files(tmp_path: Path) -> None:
    stale = tmp_path / "access" / "kubeconfig"
    stale.parent.mkdir()
    stale.write_text("server: https://127.0.0.9:6443")
    directory = access.write({"one": ONE}, tmp_path)
    assert directory == tmp_path / "access"
    assert list(directory.iterdir()) == []
    assert (tmp_path / "access.json").exists()
    assert (tmp_path / "ssh_config").read_text().startswith("Host one\n")
