"""An ssh-ng connection starts ssh without copying the process (nixidae/nixidae#1755)."""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest
from nixversion import CANNOT_EXEC, UNDER_ASAN

from huggorm_dsl.declare import NIX_2_36, NIX_2_37

# `pthread_atfork` handlers run on `fork()`, and on neither `vfork()` nor
# `posix_spawn`: the count is the number of times the process was copied.
FORK_PROBE = """
import contextlib, ctypes, sys
from huggorm_bindings import Store
from huggorm_bindings.errors import NixError
forks = 0
@ctypes.CFUNCTYPE(None)
def prepare():
    global forks
    forks += 1
# glibc's `pthread_atfork` is in libc_nonshared.a; this is what it calls.
assert ctypes.CDLL(None).__register_atfork(prepare, None, None, None) == 0
with contextlib.suppress(NixError):  # the fake ssh refuses every connection
    Store(sys.argv[1]).is_trusted_client()
print(forks)
"""

# TSAN's runtime intercepts vfork() (libtsan exports `__interceptor_vfork`),
# so the fork count there is the runtime's, not Nix's.
COUNTS_FORKS = os.environ.get("HUGGORM_SANITIZER") != "thread"

# Nix 2.36 spawns with fork() under ASan, by design: ASan's vfork()
# interceptor crashes on a coroutine stack (`linux/processes.cc:34`).
FORKS_BY_DESIGN = NIX_2_36 and UNDER_ASAN

# After that fork(), the exec failure of 2.36 reaches the caller without its
# cause. 2.37 sends the cause from a helper process.
LOSES_THE_CAUSE = FORKS_BY_DESIGN and not NIX_2_37

FAKE_SSH = """#!/bin/sh
printf '%s\\n' "$@" >> "$SSH_ARGV"
exit 1
"""


# A store that may open more than one connection starts an ssh master first;
# one that may open one starts only the command.
@pytest.mark.parametrize(
    "uri", ["ssh-ng://user@no-such-host", "ssh-ng://user@no-such-host?max-connections=1"], ids=["master", "command"]
)
@pytest.mark.skipif(not COUNTS_FORKS, reason="TSAN intercepts vfork()")
@pytest.mark.skipif(FORKS_BY_DESIGN, reason="Nix 2.37 forks under ASan")
def test_an_ssh_ng_connection_does_not_fork_the_process(tmp_path: pathlib.Path, uri: str) -> None:
    """`fork()` copies the page tables, so its cost grows with the heap.

    Measured on dynhetz: 91 ms per ssh-ng connection from ekn after it
    evaluated sg1 (about 4 GB), and the forks ran one at a time. A walk
    that opened 32 connections waited 3.3 s before its first answer.

    The fake ssh records its argv, which shows the child still runs ssh.

    Perturbation: drop `sshWithoutFork*` from a lane in `nix/versions.nix`
    and both cases fail with one fork."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ssh = bin_dir / "ssh"
    ssh.write_text(FAKE_SSH)
    ssh.chmod(0o755)
    argv = tmp_path / "argv"
    out = subprocess.run(
        [sys.executable, "-c", FORK_PROBE, uri],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "SSH_ARGV": str(argv)},
    )
    assert out.returncode == 0, out.stderr
    assert "user@no-such-host" in argv.read_text().splitlines()
    assert out.stdout.strip() == "0", out.stdout


# 2.35 also runs `ssh -O check`, through runProgram and with the caller's
# environment: that call records nothing.
FAKE_SSH_STARTED = """#!/bin/sh
case " $* " in *" -O "*) exit 1 ;; esac
printf '%s\\n' "$@" >> "$SSH_ARGV"
env > "$SSH_ENV"
echo started
head -c 8 > "$SSH_STDIN"
exit 1
"""

# The first word a client sends a daemon: WORKER_MAGIC_1, 64-bit little-endian.
WORKER_MAGIC_1 = (0x6E697863).to_bytes(8, "little")


def test_the_ssh_child_speaks_over_its_pipes(tmp_path: pathlib.Path) -> None:
    """The child's stdout reaches Nix and Nix's handshake reaches its stdin.

    Nix writes the handshake only after it read `started` from ssh's
    stdout, so the magic in the file shows both pipes. `SHELL=/bin/sh`
    is `createSSHEnv`'s, so the child got that environment."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ssh = bin_dir / "ssh"
    ssh.write_text(FAKE_SSH_STARTED)
    ssh.chmod(0o755)
    files = {name: tmp_path / name for name in ("SSH_ARGV", "SSH_ENV", "SSH_STDIN")}
    out = subprocess.run(
        [sys.executable, "-c", FORK_PROBE, "ssh-ng://user@no-such-host?max-connections=1"],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "SHELL": "/no/such/shell",
            **{name: str(path) for name, path in files.items()},
        },
    )
    assert out.returncode == 0, out.stderr
    assert files["SSH_STDIN"].read_bytes() == WORKER_MAGIC_1
    assert "SHELL=/bin/sh" in files["SSH_ENV"].read_text().splitlines()
    if COUNTS_FORKS and not FORKS_BY_DESIGN:
        assert out.stdout.strip() == "0", out.stdout


FAKE_SSH_NO_INTERPRETER = """#!/no/such/interpreter
"""

EXEC_FAILURE_PROBE = """
import sys
from huggorm_bindings import Store
from huggorm_bindings.errors import NixError
try:
    Store(sys.argv[1]).is_trusted_client()
except NixError as e:
    print(e)
"""


@pytest.mark.parametrize(
    "uri", ["ssh-ng://user@no-such-host", "ssh-ng://user@no-such-host?max-connections=1"], ids=["master", "command"]
)
def test_an_ssh_that_cannot_exec_raises_in_the_caller(tmp_path: pathlib.Path, uri: str) -> None:
    """The child reports a failed execve() through a pipe, and the caller raises.

    The interpreter is missing, so `findPath` finds ssh and execve() fails.
    `PATH` holds no other ssh: 2.37 goes on to the next one, as execvp() does."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ssh = bin_dir / "ssh"
    ssh.write_text(FAKE_SSH_NO_INTERPRETER)
    ssh.chmod(0o755)
    out = subprocess.run(
        [sys.executable, "-c", EXEC_FAILURE_PROBE, uri],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env={**os.environ, "PATH": str(bin_dir)},
    )
    assert out.returncode == 0, out.stderr
    if LOSES_THE_CAUSE:
        # "failed to start SSH connection", or "SSH master connection" on Determinate Nix.
        assert "failed to start SSH " in out.stdout, out.stdout
    else:
        assert CANNOT_EXEC in out.stdout, out.stdout
