"""The prune's LIST of one kind: what it asks for, what it retries, and for how long.

On a fresh cluster the first LIST of a kind whose CRD this apply created
answers 429 "storage is (re)initializing" (nixidae/nixidae#1176).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import httpx
import kr8s
import pytest
from kr8s.asyncio.objects import get_class

from kappy.apply import (
    MAX_BACKOFF_SECONDS,
    PRUNE_ACCEPT,
    PRUNE_LIST_RETRY_SECONDS,
    RETRY_JITTER,
    ObjectKey,
    _list_for_prune,
)
from kappy.testing import FakeApi

if TYPE_CHECKING:
    from kappy.apply import JsonValue, Resource

SELECTOR: Final = "ekn.dev/environment=airlab"
CONFIGMAP: Final[Resource] = {
    "version": "v1",
    "kind": "ConfigMap",
    "name": "configmaps",
    "singularName": "configmap",
    "namespaced": True,
}


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


def status(code: int, retry_after: int | None = None) -> kr8s.ServerError:
    body: dict[str, JsonValue] = {"kind": "Status", "message": "storage is (re)initializing", "code": code}
    if retry_after is not None:
        body["details"] = {"retryAfterSeconds": retry_after}
    return kr8s.ServerError(
        "storage is (re)initializing",
        response=httpx.Response(code, json=body, request=httpx.Request("GET", "http://api/x")),
    )


def lists(*errors: kr8s.ServerError) -> FakeApi:
    """One ConfigMap `a` in scope, listed after each of *errors* is raised in turn."""
    return FakeApi(
        resources=[CONFIGMAP],
        listed=[ObjectKey("ns", "ConfigMap", "a")],
        labels={"ekn.dev/environment": "airlab"},
        refusals={"ConfigMap": list(errors)},
    )


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


async def scan(api: FakeApi, clock: _Clock, *, jitter: float = 0.0) -> list[dict[str, JsonValue]]:
    return await _list_for_prune(
        api.as_api(),
        get_class("ConfigMap", "v1"),
        selector=SELECTOR,
        kind="ConfigMap",
        sleep=clock.sleep,
        clock=clock,
        jitter=lambda: jitter,
    )


async def test_it_asks_for_metadata_by_a_quorum_read() -> None:
    """The guards read only metadata. A cached read (`resourceVersion=0`) may
    be stale, and a delete must not be decided on one."""
    api = lists()

    await scan(api, _Clock())

    assert api.list_requests == [({"labelSelector": SELECTOR}, {"Accept": PRUNE_ACCEPT})]


async def test_it_answers_each_objects_metadata() -> None:
    listed = await scan(lists(), _Clock())

    assert [(metadata["namespace"], metadata["name"]) for metadata in listed] == [("ns", "a")]


async def test_an_object_out_of_scope_is_not_listed() -> None:
    api = lists()
    api.live[ObjectKey("ns", "ConfigMap", "a")]["labels"] = {"ekn.dev/environment": "other"}

    assert await scan(api, _Clock()) == []


async def test_storage_initializing_is_listed_again_when_the_server_asks() -> None:
    api, clock = lists(status(429, retry_after=1), status(429, retry_after=2)), _Clock()

    listed = await scan(api, clock)

    assert [metadata["name"] for metadata in listed] == ["a"]
    assert clock.slept == [1.0, 2.0]


async def test_without_an_answer_the_wait_grows_to_the_cap() -> None:
    api, clock = lists(*[status(503) for _ in range(6)]), _Clock()

    await scan(api, clock)

    assert clock.slept == [1.0, 2.0, 4.0, 8.0, MAX_BACKOFF_SECONDS, MAX_BACKOFF_SECONDS]


async def test_jitter_only_lengthens_the_wait() -> None:
    api, clock = lists(status(429, retry_after=4)), _Clock()

    await scan(api, clock, jitter=1.0)

    assert clock.slept == [4.0 * (1.0 + RETRY_JITTER)]


async def test_it_gives_up_at_the_bound() -> None:
    api, clock = lists(*[status(503) for _ in range(int(PRUNE_LIST_RETRY_SECONDS) + 5)]), _Clock()

    with pytest.raises(kr8s.ServerError):
        await scan(api, clock)

    assert clock.now <= PRUNE_LIST_RETRY_SECONDS


async def test_a_refusal_is_not_retried() -> None:
    api, clock = lists(status(403)), _Clock()

    with pytest.raises(kr8s.ServerError):
        await scan(api, clock)

    assert len(api.list_requests) == 1
    assert clock.slept == []


async def test_a_kind_with_no_list_verb_is_empty() -> None:
    api, clock = lists(status(405)), _Clock()

    assert await scan(api, clock) == []
