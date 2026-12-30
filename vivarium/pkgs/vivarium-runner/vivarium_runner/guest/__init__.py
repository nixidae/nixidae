"""What a test does in a guest, grouped by what it is about.

:class:`Machine <vivarium_runner.Machine>` holds one of each: ``vm.units``,
``vm.files``, ``vm.net``, ``vm.proc``, ``vm.memory``, ``vm.screen``, ``vm.touch``,
``vm.mouse``, ``vm.motion`` and ``vm.battery``. The guest's agent answers, or the hypervisor, so a test parses no
command output. A guest with no agent refuses each call that needs it and says so.
"""

from __future__ import annotations

from .battery import Battery as Battery, Charger as Charger
from .files import Files as Files
from .memory import Memory as Memory
from .motion import Motion as Motion
from .mouse import Mouse as Mouse
from .net import (
    Net as Net,
    Nexthop as Nexthop,
    PingInfo as PingInfo,
    RouteInfo as RouteInfo,
)
from .proc import (
    Pressure as Pressure,
    Proc as Proc,
    Stall as Stall,
)
from .screen import Screen as Screen, Shot as Shot
from .touch import Finger as Finger, Hand as Hand, Touch as Touch
from .units import Units as Units
