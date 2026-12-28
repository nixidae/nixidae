"""A sync test that never returns: no cancellation reaches pytest's thread."""

from __future__ import annotations

import threading


def test_hangs() -> None:
    threading.Event().wait()
