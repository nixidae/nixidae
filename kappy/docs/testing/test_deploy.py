from __future__ import annotations

from typing import Any

import anyio

from kappy.apply import ObjectKey, apply_and_prune
from kappy.testing import FakeApi

ENVIRONMENT_LABEL = "example.com/environment"


def config_map(name: str) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": name, "namespace": "default"},
        "data": {"greeting": "hello"},
    }


def test_a_dropped_object_is_deleted() -> None:
    api = FakeApi(
        # What the cluster serves. Every kind that the code applies is here.
        resources=[
            {
                "version": "v1",
                "kind": "ConfigMap",
                "name": "configmaps",
                "singularName": "configmap",
                "namespaced": True,
            }
        ],
        # What an earlier apply left there, with its label and its manager.
        listed=[ObjectKey("default", "ConfigMap", "old")],
        labels={ENVIRONMENT_LABEL: "dev"},
        extra_metadata={"old": {"managedFields": [{"manager": "example"}]}},
    )

    async def apply() -> None:
        await apply_and_prune(
            [config_map("new")],
            api=api.as_api(),
            environment="dev",
            environment_label=ENVIRONMENT_LABEL,
            unit_label="example.com/unit",
            field_manager="example",
        )

    anyio.run(apply)

    assert api.patched == [ObjectKey("default", "ConfigMap", "new")]
    assert api.deleted == [ObjectKey("default", "ConfigMap", "old")]
