import anyio
import kr8s.asyncio

from kappy.apply import apply_and_prune

OBJECTS = [
    {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "hello", "namespace": "default"},
        "data": {"greeting": "hello"},
    }
]


async def main() -> None:
    await apply_and_prune(
        OBJECTS,
        api=await kr8s.asyncio.api(),
        environment="dev",
        environment_label="example.com/environment",
        unit_label="example.com/unit",
        field_manager="example",
    )


anyio.run(main)
