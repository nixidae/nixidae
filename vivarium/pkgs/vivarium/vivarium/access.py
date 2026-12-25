"""The way into a run from the host, written to its `--out`.

    access.json  each guest's ssh address and forwards; the two paths below
    ssh_config   `ssh -F <out>/ssh_config <guest>`
    access/      the run's ssh key, and what a phase writes for the host:
                 a kubeconfig, a token

The runner picks a forward's host port when the run starts, so Nix
cannot write these; the session writes them once the forwards are
settled, before any guest boots.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from vivarium_runner.forward import Rule

FILE: Final = "access.json"
SSH_CONFIG: Final = "ssh_config"
DIRECTORY: Final = "access"
KEY: Final = "ssh_key"
"""In `access/`: the private key that every guest of the run lets in as root."""
PUBLIC_KEY: Final = "ssh_key.pub"
"""In each guest's `/artifacts`, where `vivarium-ssh-key` of `modules/guest.nix` reads it."""


@dataclass(frozen=True, slots=True)
class Guest:
    ssh: str | None
    """`address:port` of the guest's sshd on the host; `None` when nothing forwards it."""
    forwards: tuple[Rule, ...]


def guest(ssh: list[str], forwards: list[Rule]) -> Guest:
    """One guest's way in, from `Machine.reachable(ssh_port)` and its settled forwards."""
    return Guest(ssh=ssh[0] if ssh else None, forwards=tuple(forwards))


def document(guests: Mapping[str, Guest], out: Path) -> str:
    def rule(each: Rule) -> dict[str, object]:  # object: one JSON value of several kinds
        ports = [{"host": p.host, "guest": p.guest} for p in each.ports]
        return {"address": each.address, "ports": ports, "protocols": list(each.protocols)}

    return (
        json.dumps(
            {
                "guests": {
                    name: {"ssh": one.ssh, "forwards": [rule(each) for each in one.forwards]}
                    for name, one in guests.items()
                },
                "ssh_config": str(out / SSH_CONFIG),
                "files": str(out / DIRECTORY),
            },
            indent=2,
        )
        + "\n"
    )


def make_key(directory: Path) -> bytes:
    """A new ssh key pair: the private half into *directory*, the public line returned."""
    key = Ed25519PrivateKey.generate()
    path = directory / KEY
    path.touch(mode=0o600, exist_ok=False)
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
    )
    public = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return public + b" vivarium\n"


def ssh_config(guests: Mapping[str, Guest], key: Path) -> str:
    """A `Host` block per guest with ssh. A guest's host key is new on each
    boot, and its address is reused by the next run, so nothing is recorded."""
    blocks = []
    for name, one in guests.items():
        if one.ssh is None:
            continue
        address, _, port = one.ssh.rpartition(":")
        blocks.append(
            f"Host {name}\n"
            f"  HostName {address}\n"
            f"  Port {port}\n"
            "  User root\n"
            f'  IdentityFile "{key}"\n'
            # An agent full of keys ends the login before this one is tried.
            "  IdentitiesOnly yes\n"
            "  StrictHostKeyChecking no\n"
            "  UserKnownHostsFile /dev/null\n"
            "  LogLevel ERROR\n"
        )
    return "\n".join(blocks)


def write(guests: Mapping[str, Guest], out: Path) -> Path:
    """Both files, and an empty `access/`: a reused `--out` must not hand
    over the last run's kubeconfig, whose address may be another run's now."""
    refresh(guests, out)
    return empty(out)


def refresh(guests: Mapping[str, Guest], out: Path) -> None:
    """Both files again, `access/` untouched: a guest's forwards changed
    while it runs."""
    (out / FILE).write_text(document(guests, out))
    (out / SSH_CONFIG).write_text(ssh_config(guests, out / DIRECTORY / KEY))


def empty(out: Path) -> Path:
    """`access/`, made empty."""
    directory = out / DIRECTORY
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    # Kubeconfigs and tokens land here; a world-readable `--out` must not
    # expose them (nixidae/security#47). chmod, not mkdir's mode, so the
    # bits hold whatever the umask is.
    directory.chmod(0o700)
    return directory
