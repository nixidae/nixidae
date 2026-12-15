"""A server this process starts and stops (nixidae/nixidae#1060)."""

import os
import sys

import anyio
import pytest

from huggorm import ServerOptions, remote
from huggorm.spawn import ServerExited, spawned
from huggorm_generated import AsyncEvalState, AsyncStore


async def test_the_socket_answers_once_yielded() -> None:
    async with spawned() as path, remote.connect(path) as client:
        store = await client.acquire(AsyncStore, "dummy://")
        state = await client.acquire(AsyncEvalState, store)
        assert await (await state.eval_expr("1 + 1")).integer() == 2
    assert not await anyio.Path(os.path.dirname(path)).exists()


async def test_a_quiet_server_writes_nothing_to_stderr(capfd: pytest.CaptureFixture[str]) -> None:
    """The server's stderr is the caller's: a CLI's user reads every
    line, so a line there must be news. `-m huggorm.server` printed a
    runpy RuntimeWarning on every start."""
    async with spawned() as path, remote.connect(path) as client:
        await client.acquire(AsyncStore, "dummy://")
    assert capfd.readouterr().err == ""


_PARENT = """
import anyio, sys
from huggorm.spawn import spawned

async def main():
    async with spawned() as path:
        print(path, flush=True)
        await anyio.sleep_forever()

anyio.run(main)
"""


def _server_of(path: str) -> int | None:
    """The pid of the server listening at *path*, from its command line."""
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                with open(f"/proc/{entry}/cmdline", "rb") as cmdline:
                    if path.encode() in cmdline.read().split(b"\0"):
                        return int(entry)
            except OSError:
                continue
    return None


@pytest.mark.skipif(sys.platform != "linux", reason="macOS has no PR_SET_PDEATHSIG")
async def test_a_server_stops_when_its_parent_is_killed() -> None:
    """#1451: a SIGKILLed parent left the socket server running for ever."""
    async with await anyio.open_process([sys.executable, "-c", _PARENT]) as parent:
        assert parent.stdout is not None
        with anyio.fail_after(30):
            path = (await parent.stdout.receive()).decode().strip()
        server = _server_of(path)
        assert server is not None, path
        parent.kill()
        await parent.wait()
    with anyio.fail_after(10):
        while _server_of(path) == server:
            await anyio.sleep(0.05)


async def test_a_server_that_dies_first_is_reported() -> None:
    """Its exit status, and not a timeout: the pipe closes with it."""
    with anyio.fail_after(30), pytest.raises(ServerExited, match="status"):
        async with spawned(ServerOptions(settings={"no-such-setting": "1"})):
            pass
