# SPDX-License-Identifier: Apache-2.0

import contextlib
import os
import signal
from typing import Final

import anyio
import structlog
from pynixd import startup
from pynixd.config import PynixdSettings
from pynixd.instance import Server

from .central_store import LOCAL, builder_local_spec
from .setup import configure_logging, install_nss

log = structlog.get_logger(__name__)

POD_ENV: Final = "KUBE_POD_NAME"
"""The builder DaemonSet sets it (`kubenix/node-builders.nix`)."""


async def _until_left(server: Server) -> None:
    """Serve until SIGTERM, then until central took the last build away. The next pod builds beside this one."""
    with anyio.open_signal_receiver(signal.SIGTERM) as signals:
        async for _signal in signals:
            break
    await server.leave()


async def _main() -> None:
    settings = PynixdSettings()
    if (pod := os.environ.get(POD_ENV)) and settings.reverse_initiator.store_id is None:
        # The pod's name, not the node's: two pods of the DaemonSet serve one node while the older one leaves.
        settings.reverse_initiator.store_id = pod
    configure_logging(settings.log_level)
    log.info("pynixd_nixkube_builder_starting")
    install_nss()

    # `spec.to_store`, not `LocalSocketStore(spec)`. See central_main.py. The
    # volume carries its own `db/db.sqlite`, so the fast paths have a database
    # to read here too.
    local_store = builder_local_spec(settings).to_store(str(LOCAL))

    server = Server(stores={LOCAL: local_store}, settings=settings)

    async with server:
        log.info("pynixd_nixkube_builder_running")
        if settings.reverse_initiators:
            await _until_left(server)
        else:
            await server.wait_finished()


def main() -> None:
    with contextlib.suppress(KeyboardInterrupt):
        startup.run(_main)
