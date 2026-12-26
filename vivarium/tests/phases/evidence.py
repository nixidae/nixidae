#!/usr/bin/env python3
"""Collect something from the guest, whatever failed before this ran."""

from __future__ import annotations

from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    await vms.one.files.write_text("/artifacts/failed-units", "\n".join(await vms.one.units.failed()))
    print("[test] collected the failed units")
