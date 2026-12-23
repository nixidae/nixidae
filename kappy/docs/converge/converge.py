import sys

import anyio
import kr8s.asyncio

from kappy.directapply import converge_direct

OBJECTS = [
    {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "hello", "namespace": "default"},
        "data": {"greeting": "hello"},
    }
]


async def main() -> None:
    report, _desired = await converge_direct(
        OBJECTS,
        api=await kr8s.asyncio.api(),
        environment="dev",
        environment_label="example.com/environment",
        unit_label="example.com/unit",
        field_manager="example",
    )
    print(f"{report.applied} applied, {report.skipped} skipped")
    for failure in report.failures:
        print(f"{failure.key}: {failure.error}", file=sys.stderr)
    if not report.ok:
        sys.exit(1)


anyio.run(main)
