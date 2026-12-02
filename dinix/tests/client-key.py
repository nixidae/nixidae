"""Write the test's ssh client key into $out, the same bytes on every build.

The image's sshd names `authorized_keys` here, and nix2container records each
layer's digest when it builds the image. A key made with `ssh-keygen` differs
per build, so a store that built the key itself copied an image that another
store hashed, and the digest did not match.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

out = Path(os.environ["out"])
out.mkdir()
key = Ed25519PrivateKey.from_private_bytes(hashlib.sha256(b"dinix-test").digest())
# PKCS#8 and not OpenSSH's own format, which holds a random check number.
(out / "id_ed25519").write_bytes(
    key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
)
public = key.public_key().public_bytes(
    serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
)
for name in ("id_ed25519.pub", "authorized_keys"):
    (out / name).write_bytes(public + b" dinix-test\n")
