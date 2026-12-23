"""vivarium-egress-rules PRIORITY: remove the kernel's own rule 0 for the local table.

networkd adds the rule that replaces it, at PRIORITY, once it has
configured `egress`. Both families get that rule before either loses rule
0, so the namespace is never without a local table.
"""

from __future__ import annotations

import socket
import sys

from pyroute2 import IPRoute
from pyroute2.netlink.rtnl import RTMGRP_IPV4_RULE, RTMGRP_IPV6_RULE

FAMILIES = (socket.AF_INET, socket.AF_INET6)
LOCAL = 255


def priorities(route: IPRoute, family: int) -> set[int]:
    """The priorities of *family*'s rules for the local table."""
    return {
        # The kernel leaves a priority of 0 out.
        rule.get("priority") or 0
        for rule in route.get_rules(family=family)
        if (rule.get("table") or rule["table"]) == LOCAL
    }


def main(argv: list[str]) -> None:
    wanted = int(argv[0])
    with IPRoute() as route:
        # Before the first read, so a rule added in between is still news.
        route.bind(groups=RTMGRP_IPV4_RULE | RTMGRP_IPV6_RULE)
        while not all(wanted in priorities(route, family) for family in FAMILIES):
            for _ in route.get():
                pass
        for family in FAMILIES:
            if 0 in priorities(route, family):
                route.rule("del", family=family, priority=0, table=LOCAL)


if __name__ == "__main__":
    main(sys.argv[1:])
