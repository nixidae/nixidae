from __future__ import annotations

from typing import Final

from conventions import apply_and_prune

from kappy.apply import ObjectKey, Resource
from kappy.testing import FakeApi

# No `Widget`: every kind kr8s has no builtin class for is unserved. That is
# what makes the "skipped rather than fatal" test a test of `_extra_classes`
# and not of `discover`.
CONFIGMAP: Final[Resource] = {
    "version": "v1",
    "kind": "ConfigMap",
    "name": "configmaps",
    "singularName": "configmap",
    "namespaced": True,
}
STALE: Final = ObjectKey("ns", "ConfigMap", "stale-one")


def _api() -> FakeApi:
    # `objects=[]` in these tests: the apply half never runs, isolating
    # `prune_kinds`' additive scan.
    return FakeApi(resources=[CONFIGMAP], listed=[STALE], labels={"ekn.dev/environment": "disc"})


async def test_prune_kinds_is_scanned_even_when_absent_from_the_current_apply() -> None:
    api = _api()

    await apply_and_prune([], api=api.as_api(), environment="disc", prune=True, prune_kinds={"ConfigMap": "v1"})

    assert api.swept == ["ConfigMap"]
    assert api.deleted == [STALE]


async def test_a_prune_deletes_in_the_background() -> None:
    """nixidae/nixidae#1264: with no policy a Job's default is `orphan`, and
    its Pods outlived it, each holding its image on the node."""
    api = _api()

    await apply_and_prune([], api=api.as_api(), environment="disc", prune=True, prune_kinds={"ConfigMap": "v1"})

    assert api.deleted == [STALE]
    assert api.propagation == ["Background"]


async def test_a_kind_the_cluster_does_not_serve_is_skipped_rather_than_fatal() -> None:
    """`apiMappings` is what the configuration knows, not what this cluster
    has. A mapping for a CRD that was never installed must not abandon a
    prune whose apply half already ran."""
    api = _api()

    await apply_and_prune(
        [],
        api=api.as_api(),
        environment="disc",
        prune=True,
        prune_kinds={"ConfigMap": "v1", "Widget": "example.com/v1"},
    )

    assert api.swept == ["ConfigMap"]
    assert api.deleted == [STALE]


async def test_prune_kinds_none_preserves_current_behavior_of_scanning_nothing_extra() -> None:
    api = _api()

    await apply_and_prune([], api=api.as_api(), environment="disc", prune=True, prune_kinds=None)

    assert api.swept == []
    assert api.deleted == []
