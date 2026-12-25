"""Messages of this guest's journal, read with libsystemd."""

from __future__ import annotations

import re
from collections.abc import Iterator

import anyio
import anyio.to_thread
from systemd.journal import Reader

RECHECK = 1.0
"""Seconds one wait for a change may take: a cancelled call ends within it."""


def open_journal(unit: str | None, since: float | None, invocation: str | None) -> Reader:
    """A reader at the first entry that *unit*, *since* and *invocation* let through."""
    reader = Reader()
    if unit is not None:
        # What `journalctl --unit` matches: the unit's processes, then the
        # manager and root's daemons where they speak about it.
        for match in ({"_SYSTEMD_UNIT": unit}, {"_PID": 1, "UNIT": unit}, {"_UID": 0, "OBJECT_SYSTEMD_UNIT": unit}):
            reader.add_match(**match)
            reader.add_disjunction()
    if invocation is not None:
        reader.add_conjunction()
        reader.add_match(_SYSTEMD_INVOCATION_ID=invocation)
    if since is not None:
        # An int is microseconds to it.
        reader.seek_realtime(float(since))
    return reader


def text(message: object) -> str:
    """An entry's MESSAGE: libsystemd gives bytes for one that is not UTF-8, and an entry can have none."""
    if isinstance(message, bytes):
        return message.decode(errors="replace")
    return "" if message is None else str(message)


def matching(reader: Reader, pattern: str | None) -> Iterator[str]:
    """The messages from where *reader* is, those *pattern* is found in."""
    wanted = re.compile(pattern or "")
    for entry in reader:
        if wanted.search(message := text(entry.get("MESSAGE"))):
            yield message


async def messages(
    unit: str | None, pattern: str | None, since: float | None, invocation: str | None
) -> tuple[str, ...]:
    """Every message, oldest first."""

    def read() -> tuple[str, ...]:
        with open_journal(unit, since, invocation) as reader:
            return tuple(matching(reader, pattern))

    return await anyio.to_thread.run_sync(read)


async def wait_message(unit: str | None, pattern: str, since: float | None, timeout: float) -> str | None:
    """The first message *pattern* is found in, past or to come; None after *timeout*."""
    reader = await anyio.to_thread.run_sync(open_journal, unit, since, None)
    try:
        with anyio.move_on_after(timeout):
            while True:
                found: str | None = await anyio.to_thread.run_sync(next, matching(reader, pattern), None)
                if found is not None:
                    return found
                await anyio.to_thread.run_sync(reader.wait, RECHECK)
        return None
    finally:
        reader.close()
