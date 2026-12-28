"""The container backend's config and id parsing, without a container.

The boot itself is `nix build --file . checks.container`'s job, by hand; this is
what a mistake in the pure half looks like before anything runs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from vivarium_runner.container import (
    AGENT_DIR,
    CAPABILITIES,
    SUBORDINATE_IDS,
    Range,
    no_sync,
    oci_config,
    subordinate,
)


def config(**changes: Any) -> dict[str, Any]:
    args: dict[str, Any] = dict(
        hostname="one",
        init="/nix/store/t-nixos-system-one/init",
        setpriv="/nix/store/u-util-linux/bin/setpriv",
        rootfs=Path("/run/r/root"),
        store="/nix",
        agent_dir=Path("/run/r/agent"),
        artifacts=Path("/out/artifacts/one"),
        uid=1000,
        gid=100,
        subuid=Range(100000, 65536),
        subgid=Range(200000, 65536),
    )
    # The OCI config is an open JSON document. crun reads its keys, and
    # these tests read the same keys, so it stays a dict of Any.
    return cast("dict[str, Any]", oci_config(**(args | changes)))


def destinations(cfg: dict[str, Any]) -> list[str]:
    return [mount["destination"] for mount in cfg["mounts"]]


class TestOciConfig:
    def test_init_dies_with_crun(self) -> None:
        """Without the pdeathsig, a SIGKILLed crun left the guest running."""
        args = config()["process"]["args"]
        assert args == [
            "/nix/store/u-util-linux/bin/setpriv",
            "--pdeathsig",
            "KILL",
            "--",
            "/nix/store/t-nixos-system-one/init",
        ]

    def test_a_console_for_systemd(self) -> None:
        assert config()["process"]["terminal"] is True

    def test_root_and_the_range_are_mapped(self) -> None:
        linux = config()["linux"]
        assert linux["uidMappings"] == [
            {"containerID": 0, "hostID": 1000, "size": 1},
            {"containerID": 1, "hostID": 100000, "size": SUBORDINATE_IDS},
        ]
        assert linux["gidMappings"][0]["hostID"] == 100
        assert linux["gidMappings"][1]["hostID"] == 200000

    def test_every_capability_in_its_own_namespace(self) -> None:
        """An empty set fails every `User=` service at the GROUP step."""
        caps = config()["process"]["capabilities"]
        assert caps["bounding"] == caps["effective"] == caps["permitted"] == CAPABILITIES
        assert "CAP_SETGID" in CAPABILITIES and len(CAPABILITIES) == 41

    def test_its_own_namespaces(self) -> None:
        kinds = {ns["type"] for ns in config()["linux"]["namespaces"]}
        assert kinds == {"pid", "ipc", "uts", "mount", "cgroup", "network", "user"}

    def test_the_agent_lands_on_the_run_tmpfs(self) -> None:
        """crun mounts in order: a bind before the tmpfs would be hidden."""
        order = destinations(config())
        assert order.index(AGENT_DIR) > order.index("/run")

    def test_the_store_is_an_overlay_over_the_hosts(self) -> None:
        """Writes stay in the run. Not all of /nix: unprivileged, that
        lower fails where the host's store is a mount of its own."""
        nix = [m for m in config()["mounts"] if m["destination"].startswith("/nix")]
        assert [m["destination"] for m in nix] == ["/nix/store"]
        assert nix[0]["type"] == "overlay"
        assert "lowerdir=/nix/store" in nix[0]["options"]
        assert "upperdir=/run/r/root/.nix-upper" in nix[0]["options"]
        assert "userxattr" in nix[0]["options"]

    def test_tmp_is_the_rootfs_and_not_a_tmpfs(self) -> None:
        """A tmpfs /tmp put the pynixd suites' stores in host memory (nixidae/nixidae#1258)."""
        assert "/tmp" not in destinations(config())

    def test_a_flush_is_free_unless_a_store_is_kept(self) -> None:
        """The rootfs dies with the run, and a kept store does not."""
        assert "seccomp" in config()["linux"]
        assert "seccomp" not in config(kept=Path("/state/kept"))["linux"]
        assert "seccomp" not in config(disk_flush=True)["linux"]

    def test_the_filter_names_the_32_bit_architectures(self) -> None:
        """seccomp kills a program of an architecture the filter does not name."""
        x86, arm = no_sync("x86_64"), no_sync("aarch64")
        assert x86 is not None and arm is not None
        assert x86["architectures"] == ["SCMP_ARCH_X86_64", "SCMP_ARCH_X86", "SCMP_ARCH_X32"]
        assert arm["architectures"] == ["SCMP_ARCH_AARCH64", "SCMP_ARCH_ARM"]
        assert no_sync("riscv64") is None

    def test_sysfs_is_read_only(self) -> None:
        """Writable, it starts udevd, which gets no uevents in a user
        namespace, and networkd then never configures vec0."""
        sysfs = next(m for m in config()["mounts"] if m["destination"] == "/sys")
        assert "ro" in sysfs["options"]

    def test_the_cgroup_is_writable(self) -> None:
        cgroup = next(m for m in config()["mounts"] if m["destination"] == "/sys/fs/cgroup")
        assert "rw" in cgroup["options"]

    def test_in_the_sandbox_the_guest_shares_the_builds_ids(self) -> None:
        """A uid-range build is root with 65536 ids and no /etc/subuid:
        no user namespace of the guest's own, and no mappings to write."""
        linux = config(subuid=None, subgid=None)["linux"]
        assert "user" not in {ns["type"] for ns in linux["namespaces"]}
        assert "uidMappings" not in linux and "gidMappings" not in linux

    def test_a_store_of_binds_is_bound_read_only(self) -> None:
        """An overlay lower does not show submounts, and the sandbox's store
        is one bind per input."""
        store = next(m for m in config(writable_store=False)["mounts"] if m["destination"] == "/nix/store")
        assert store["type"] == "bind"
        assert store["options"] == ["rbind", "ro"]

    def test_the_cgroup_is_a_plain_cgroup2_mount(self) -> None:
        """OCI's `cgroup` makes crun read the runner's /sys/fs/cgroup."""
        cgroup = next(m for m in config()["mounts"] if m["destination"] == "/sys/fs/cgroup")
        assert cgroup["type"] == "cgroup2"

    def test_artifacts_only_when_given(self) -> None:
        assert "/artifacts" in destinations(config())
        assert "/artifacts" not in destinations(config(artifacts=None))


class TestSubordinate:
    def test_by_name_or_by_number(self, tmp_path: Path) -> None:
        path = tmp_path / "subuid"
        path.write_text("alice:100000:65536\n1001:300000:65536\n")
        assert subordinate(path, "alice", 1000) == Range(100000, 65536)
        assert subordinate(path, "bob", 1001) == Range(300000, 65536)

    def test_none_for_a_user_with_no_range(self, tmp_path: Path) -> None:
        path = tmp_path / "subuid"
        path.write_text("alice:100000:65536\n")
        assert subordinate(path, "bob", 1001) is None

    def test_none_for_no_file(self, tmp_path: Path) -> None:
        assert subordinate(tmp_path / "absent", "alice", 1000) is None
