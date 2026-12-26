"""The client evaluates its own tree on the server (nixidae/nixidae#738).

The tree lives on the client's disk only. The server reads it through
callbacks, so a read that escapes to the server's disk fails.

The client shows the server its tracked files only: `scratch/` is on
the client's disk and never reaches the server. Then the same
evaluation runs timed, at the link the test declares.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from vivarium_runner import FileKind, Machine, Machines

ROOT = "/root/project"
KEY = "/root/.ssh/id_ed25519"
FILES = "/root/files"
SCRATCH_FILES = 2000


async def evaluate(client: Machine, settings: dict[str, Any], *extra: str) -> dict[str, Any]:
    # Any: the client's JSON report, read field by field below.
    result = await client.succeed(
        " ".join(
            [
                settings["python"],
                settings["client"],
                f"--server {settings['server']} --key {KEY} --python {settings['python']}",
                f"--root {ROOT} --files {FILES}",
                *extra,
            ]
        ),
        timeout=600,
    )
    report: dict[str, Any] = json.loads(result.stdout)
    return report


async def test(vms: Machines) -> None:
    server, client = vms.server, vms.client
    settings = vms.settings

    await client.succeed(f"mkdir -p /root/.ssh && ssh-keygen -q -t ed25519 -N '' -f {KEY}")
    await server.files.make_directory("/root/.ssh", mode=0o700)
    await server.files.append_text("/root/.ssh/authorized_keys", await client.files.read_text(f"{KEY}.pub"))
    await server.units.wait("sshd.service")

    token = secrets.token_hex(8)
    await client.files.copy(settings["project"], ROOT)
    await client.files.write_text(f"{ROOT}/live.txt", f"{token}\n")
    tracked = await client.files.find(ROOT, kind=FileKind.FILE)
    await client.files.write_text(FILES, "".join(f"{path.removeprefix(f'{ROOT}/')}\n" for path in tracked))
    await client.succeed(
        f"mkdir {ROOT}/scratch && for i in $(seq {SCRATCH_FILES}); do echo $i > {ROOT}/scratch/$i; done"
    )
    assert not await server.files.exists(ROOT), f"{ROOT} is there"

    report = await evaluate(client, settings, f"--escape 'builtins.readFile {ROOT}/hello.txt'", "--repeat 2")
    print(f"[test] report: {json.dumps(report, indent=2)}")

    value = report["value"]
    if value["imported"] != 42 or value["joined"] != "hello\n" or value["live"] != f"{token}\n":
        raise AssertionError(f"wrong values: {value}")
    if value["listed"] != {"x.nix": "regular"}:
        raise AssertionError(f"wrong readDir: {value['listed']}")
    assert (await server.files.stat(f"{value['copied']}/a.txt"))["kind"] == FileKind.FILE
    assert not await server.files.exists(f"{report['mounted_at']}/scratch"), f"{report['mounted_at']}/scratch is there"
    if report["calls_mount"]:
        raise AssertionError(f"a mount at a known path read the client: {report['calls_mount']}")
    if report["hidden_asked"]:
        raise AssertionError(f"the server asked for hidden paths: {report['hidden_asked']}")
    error = report["escape_error"]
    if "does not exist" not in error:
        raise AssertionError(f"an absolute path did not fail on the server: {error!r}")
    print(f"[test] the server reads the client's tracked files, and an absolute path fails: {error}")

    # The declared link, as the client sees it: the proof it is shaped.
    rtt = (await client.net.ping(settings["server"], 5))["average_ms"]
    timed = await evaluate(client, settings, "--repeat 2")
    cold, warm = timed["passes"]
    print(
        f"[test] link {settings['linkName']} (round trip {rtt} ms): connect {timed['seconds']['connect']:.2f} s,"
        f" cold {cold['seconds']:.3f} s for {sum(cold['calls'].values())} callbacks,"
        f" warm {warm['seconds']:.3f} s for {sum(warm['calls'].values())} callbacks"
    )
