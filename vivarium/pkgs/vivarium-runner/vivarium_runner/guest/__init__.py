"""What a test does in a guest, grouped by what it is about.

:class:`Machine <vivarium_runner.Machine>` holds one of each: ``vm.units``,
``vm.files``, ``vm.net`` and ``vm.proc``. The guest's agent answers, so a test parses no
command output. A guest with no agent refuses each call and says so.
"""

from __future__ import annotations

from .files import Files as Files
from .net import (
    Net as Net,
    Nexthop as Nexthop,
    PingInfo as PingInfo,
    RouteInfo as RouteInfo,
)
from .proc import Proc as Proc
from .units import Units as Units
