"""The agent's process and socket lists against this process's own."""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess

import anyio
import pytest
from vivarium_agent.agent import Agent


def test_a_child_is_listed_with_its_whole_name_and_command(tmp_path: object) -> None:
    link = f"{tmp_path}/a-name-longer-than-fifteen"
    # Not /bin/sh: busybox there, as in a build sandbox, refuses a name it does not know.
    bash = shutil.which("bash")
    assert bash is not None
    os.symlink(bash, link)
    with subprocess.Popen([link, "-c", "read line", "an argument"], stdin=subprocess.PIPE) as child:
        try:
            found = {process["pid"]: process for process in anyio.run(Agent().exposed_processes)}
        finally:
            child.kill()
    assert found[child.pid]["ppid"] == os.getpid()
    assert found[child.pid]["name"] == "a-name-longer-than-fifteen"
    assert found[child.pid]["cmdline"] == f"{link} -c read line an argument"
    assert found[child.pid]["argv"] == (link, "-c", "read line", "an argument")
    assert list(found) == sorted(found)


def test_a_process_has_its_environment_and_program_and_a_zombie_is_not_alive() -> None:
    agent = Agent()
    cat = shutil.which("cat")
    assert cat is not None

    async def main() -> None:
        # Not `with`: a zombie is a child nobody waited for.
        child = subprocess.Popen([cat], stdin=subprocess.PIPE, env={"GREETING": "a=b\nc"})
        try:
            assert await agent.exposed_process_alive(child.pid)
            assert await agent.exposed_process_environment(child.pid) == {"GREETING": "a=b\nc"}
            assert await agent.exposed_process_program(child.pid) == os.path.realpath(cat)
            await agent.exposed_signal_process(child.pid, signal.SIGKILL)
            with anyio.fail_after(10):
                while await agent.exposed_process_alive(child.pid):
                    await anyio.sleep(0.01)
            os.kill(child.pid, 0)
        finally:
            child.kill()
            child.communicate()
        with pytest.raises(ProcessLookupError):
            await agent.exposed_signal_process(child.pid, signal.SIGTERM)
        with pytest.raises(OSError, match="No such"):
            await agent.exposed_process_environment(child.pid)

    anyio.run(main)


def test_only_a_listening_port_is_listed() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server, socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        ports = anyio.run(Agent().exposed_listening)
        assert server.getsockname()[1] in ports
        assert bound.getsockname()[1] not in ports
