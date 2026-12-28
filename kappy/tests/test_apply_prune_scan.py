"""The prune's scan: every kind listed before anything is deleted, several at once.

One LIST against sg1 costs two round trips, 18 ms; 345 kinds one at a time took
8.1 s of an unchanged deploy (nixidae/nixidae#1755).
"""

from __future__ import annotations

import kr8s
import pytest
from conventions import ENVIRONMENT_LABEL, FIELD_MANAGER, UNIT_LABEL
from kr8s.asyncio.objects import APIObject, new_class

from kappy.apply import LIST_CONCURRENCY, PRUNE_OPT_OUT_ANNOTATION, ObjectKey, Resource, prune_generation
from kappy.testing import FakeApi

IN_SCOPE = {ENVIRONMENT_LABEL: "env"}


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


def _desired(kinds: list[str]) -> dict[ObjectKey, type[APIObject]]:
    """One kept object per kind, so the prune scans each of them."""
    return {ObjectKey("ns", kind, "kept"): new_class(kind, "example.com/v1", namespaced=True) for kind in kinds}


def _served(kinds: list[str]) -> list[Resource]:
    """Each kind where `new_class` puts it: the lowercased Kind plus "s"."""
    return [
        {
            "version": "example.com/v1",
            "kind": kind,
            "name": f"{kind.lower()}s",
            "singularName": kind.lower(),
            "namespaced": True,
        }
        for kind in kinds
    ]


async def _prune(api: FakeApi, kinds: list[str], *, dry_run: bool = False) -> list[ObjectKey]:
    pruned = await prune_generation(
        api.as_api(),
        desired=_desired(kinds),
        environment="env",
        environment_label=ENVIRONMENT_LABEL,
        unit_label=UNIT_LABEL,
        delivery_managers={FIELD_MANAGER},
        dry_run=dry_run,
    )
    return [item.key for item in pruned]


async def test_the_kinds_are_listed_at_once_up_to_the_bound() -> None:
    kinds = [f"Widget{n}" for n in range(3 * LIST_CONCURRENCY)]
    api = FakeApi(resources=_served(kinds), list_seconds=0.01)

    await _prune(api, kinds)

    assert api.most_in_flight == LIST_CONCURRENCY


async def test_a_failed_list_raises_itself_and_deletes_nothing() -> None:
    """A kind listed later than a stale object's kind must not have let that object go.

    The error is the `kr8s.ServerError` and not an `ExceptionGroup`: every caller catches the former.
    """
    kinds = [f"Widget{n}" for n in range(LIST_CONCURRENCY)]
    api = FakeApi(
        resources=_served(kinds),
        listed=[ObjectKey("ns", kind, "stale") for kind in kinds[:-1]],
        labels=IN_SCOPE,
        deny={kinds[-1]: 500},
    )

    with pytest.raises(kr8s.ServerError):
        await _prune(api, kinds)

    assert api.deleted == []


async def test_what_was_listed_is_still_pruned() -> None:
    kinds = [f"Widget{n}" for n in range(2 * LIST_CONCURRENCY)]
    api = FakeApi(
        resources=_served(kinds),
        listed=[ObjectKey("ns", kind, "stale") for kind in kinds],
        labels=IN_SCOPE,
        list_seconds=0.001,
    )

    await _prune(api, kinds)

    assert sorted(api.deleted) == sorted(ObjectKey("ns", kind, "stale") for kind in kinds)


async def test_an_object_that_opts_out_of_prune_stays() -> None:
    """sg1: a pruned ObjectBucketClaim took its bucket and every object in it along."""
    kinds = ["Widget"]
    api = FakeApi(
        resources=_served(kinds),
        listed=[ObjectKey("ns", "Widget", "bucket"), ObjectKey("ns", "Widget", "stale")],
        labels=IN_SCOPE,
        extra_metadata={"bucket": {"annotations": {PRUNE_OPT_OUT_ANNOTATION: "true"}}},
    )

    await _prune(api, kinds)

    assert api.deleted == [ObjectKey("ns", "Widget", "stale")]


async def test_a_dry_run_answers_what_the_prune_deletes_and_deletes_nothing() -> None:
    kinds = ["Gadget", "Widget"]
    api = FakeApi(
        resources=_served(kinds),
        listed=[ObjectKey("ns", kind, name) for kind in kinds for name in ("bucket", "owned", "stale")],
        labels=IN_SCOPE,
        extra_metadata={
            "bucket": {"annotations": {PRUNE_OPT_OUT_ANNOTATION: "true"}},
            "owned": {"ownerReferences": [{"kind": "Owner", "name": "o"}]},
        },
    )

    predicted = await _prune(api, kinds, dry_run=True)

    assert api.deleted == []
    assert predicted == [ObjectKey("ns", kind, "stale") for kind in kinds]
    assert await _prune(api, kinds) == predicted
    assert api.deleted == predicted


def _pool(group: str, name: str = "addresspools") -> Resource:
    return {
        "version": f"{group}/v1",
        "kind": "AddressPool",
        "name": name,
        "singularName": "addresspool",
        "namespaced": True,
    }


APPLIED_POOL = {ObjectKey("ns", "AddressPool", "kept"): new_class("AddressPool", "a.example/v1", namespaced=True)}


async def _prune_pools(
    api: FakeApi,
    desired: dict[ObjectKey, type[APIObject]],
    prune_kinds: dict[str, str] | None = None,
) -> list[tuple[str, str]]:
    pruned = await prune_generation(
        api.as_api(),
        desired=desired,
        environment="env",
        environment_label=ENVIRONMENT_LABEL,
        unit_label=UNIT_LABEL,
        delivery_managers={FIELD_MANAGER},
        prune_kinds=prune_kinds,
    )
    return [(item.cls.version, item.key.name) for item in pruned]


def _pools(*names: str, both: bool = False, written_by: str = FIELD_MANAGER, subresource: bool = False) -> FakeApi:
    """`stale-b` is of the group that the apply holds no object of; the other names are of `a.example`.

    With *both*, each object is in the two groups, as an Event is in `v1` and `events.k8s.io/v1`.
    """
    return FakeApi(
        resources=[
            *([_pool("c.example", "addresspools/status")] if subresource else []),
            _pool("a.example"),
            _pool("b.example"),
        ],
        listed=[ObjectKey("ns", "AddressPool", name) for name in names],
        labels=IN_SCOPE,
        api_versions={name: "b.example/v1" if name == "stale-b" else "a.example/v1" for name in names if not both},
        extra_metadata={
            "stale-a": {"uid": "one"},
            "stale-b": {"managedFields": [{"manager": written_by}]},
        },
    )


@pytest.mark.parametrize("prune_kinds", [None, {"AddressPool": "a.example/v1"}, {"AddressPool": "b.example/v1"}])
async def test_a_kind_of_two_groups_is_pruned_in_both(prune_kinds: dict[str, str] | None) -> None:
    """sg1, 2026-12-17: a deploy left the last AddressPool of one group, because it applied one of the other."""
    api = _pools("kept", "stale-a", "stale-b")

    pruned = await _prune_pools(api, APPLIED_POOL, prune_kinds)

    assert pruned == [("a.example/v1", "stale-a"), ("b.example/v1", "stale-b")]
    assert ObjectKey("ns", "AddressPool", "kept") in api.live


async def test_a_mapping_to_one_group_covers_the_other() -> None:
    pruned = await _prune_pools(_pools("stale-b"), {}, {"AddressPool": "a.example/v1"})

    assert pruned == [("b.example/v1", "stale-b")]


async def test_a_foreign_object_of_the_second_group_stays() -> None:
    """sg1: Velero copies our labels from its Schedule to each Backup, and CloudNativePG has a Backup too."""
    api = _pools("kept", "stale-b", written_by="velero-server")

    assert await _prune_pools(api, APPLIED_POOL) == []
    assert api.deleted == []


async def test_a_subresource_is_not_a_kind_to_list() -> None:
    api = _pools("kept", subresource=True)

    await _prune_pools(api, APPLIED_POOL)

    assert api.swept == ["AddressPool", "AddressPool"]


async def test_an_object_that_two_groups_serve_is_deleted_once() -> None:
    api = _pools("stale-a", both=True)

    assert await _prune_pools(api, APPLIED_POOL, {"AddressPool": "b.example/v1"}) == [("a.example/v1", "stale-a")]


async def test_an_applied_object_stays_in_the_other_group_too() -> None:
    api = _pools("kept", both=True)

    assert await _prune_pools(api, APPLIED_POOL, {"AddressPool": "b.example/v1"}) == []
