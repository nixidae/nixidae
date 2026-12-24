"""`huggorm.testing`: the store fixtures other suites load as a plugin."""

import os
import pathlib
import shutil
import sys

import anyio
import pytest

import huggorm
from huggorm.testing import environment, settings


async def test_a_local_environment_is_a_chroot_store_under_its_root(tmp_path: pathlib.Path) -> None:
    root = tmp_path / "root"
    with environment.nix_environment("local", root, allow_system_store=False) as env:
        assert env.store_uri == f"local://?root={root}"
        async with huggorm.AsyncSession() as session:
            store = session.store(env.store_uri)
            added = await store.add_to_store("fixture", b"fixture\n", method=huggorm.ContentAddressMethod.FLAT)
            path = await store.print_store_path(added)
        assert path.startswith("/nix/store/")
        assert env.physical_path(path).read_bytes() == b"fixture\n"
    assert not root.exists()


@pytest.mark.live
def test_a_daemon_environment_serves_its_store_on_its_own_socket(tmp_path: pathlib.Path) -> None:
    root = tmp_path / "root"
    with environment.nix_environment("daemon", root, allow_system_store=False) as env:
        assert env.store_uri.startswith("unix://")
        assert (root / "nix" / "store").is_dir()
        assert env.store_uri_matches("daemon")
    assert not root.exists()


def test_the_system_store_is_not_relocated(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    monkeypatch.setenv(environment.SYSTEM_STORE_ENV, "1")
    with environment.nix_environment("local", tmp_path / "root") as env:
        assert env.store_uri == "local://"
        assert env.physical_path("/nix/store/x") == pathlib.Path("/nix/store/x")


def test_an_unknown_backend_is_refused(tmp_path: pathlib.Path) -> None:
    with (
        pytest.raises(ValueError, match="unknown Nix test backend"),
        environment.nix_environment("ssh", tmp_path),
    ):
        pass


def test_only_directories_under_the_root_become_writable(tmp_path: pathlib.Path) -> None:
    outside = tmp_path / "outside"
    package = tmp_path / "root" / "package"
    outside.mkdir()
    package.mkdir(parents=True)
    file = package / "file"
    file.touch()
    file.chmod(0o444)
    (package / "link").symlink_to(outside)
    outside.chmod(0o555)
    package.chmod(0o555)

    environment.make_directories_writable(tmp_path / "root")

    assert package.stat().st_mode & 0o777 == 0o755
    assert file.stat().st_mode & 0o777 == 0o444
    assert outside.stat().st_mode & 0o777 == 0o555


_LEAVES_A_READ_ONLY_DIRECTORY = """
def test_leaves_a_read_only_directory(tmp_path):
    package = tmp_path / "package"
    package.mkdir()
    (package / "link").symlink_to("/dev/null")
    package.chmod(0o555)
"""


async def test_a_run_leaves_a_directory_that_can_be_deleted(tmp_path: pathlib.Path) -> None:
    suite = tmp_path / "test_suite.py"
    await anyio.Path(suite).write_text(_LEAVES_A_READ_ONLY_DIRECTORY)
    basetemp = tmp_path / "basetemp"
    # The child runs elsewhere, and must import the huggorm under test.
    path = os.pathsep.join([str(pathlib.Path(huggorm.__file__).parent.parent), *sys.path])
    await anyio.run_process(
        [sys.executable, "-m", "pytest", "-p", "huggorm.testing.environment", f"--basetemp={basetemp}", str(suite)],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": path},
    )
    assert list(basetemp.glob("*/package/link"))
    shutil.rmtree(basetemp)


def test_a_setting_change_names_the_old_and_the_new_value() -> None:
    assert settings._changes({"a": "1", "b": "2"}, {"a": "1", "b": "3", "c": "4"}) == [
        "b: '2' -> '3'",
        "c: None -> '4'",
    ]
