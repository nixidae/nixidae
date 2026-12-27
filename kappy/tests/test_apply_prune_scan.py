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
