"""vivarium-cache-online URL: wait until the binary cache at URL answers. The unit's timeout ends the wait."""

from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request

# A guest that is still booting announces nothing to this one.
POLL = 0.2


def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/nix-cache-info", timeout=2) as response:
            return bool(response.status == 200)
    except (urllib.error.URLError, OSError):
        return False


if __name__ == "__main__":
    while not answers(sys.argv[1]):
        time.sleep(POLL)
