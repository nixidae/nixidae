"""A kr8s ``Api`` double, for tests of code that applies and prunes.

Shipped with kappy rather than kept in its tests, because callers of the engine
test against the same double.
"""

from __future__ import annotations

import json
import re
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, cast

import anyio
import httpx
import kr8s

from .apply import CLUSTER_SCOPED, ObjectKey

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from kr8s.asyncio import Api

    from .apply import JsonValue, Resource

type Metadata = dict[str, JsonValue]


class _FakeResponse:
    # kr8s reads `Warning` off the headers of every apply response and logs
    # each one, so a fake with no `headers` raises rather than applying.
    def __init__(self, data: dict[str, JsonValue], headers: dict[str, str] | None = None) -> None:
        self._data = data
        self.headers = headers or {}

    def json(self) -> dict[str, JsonValue]:
        return self._data


def _selected(metadata: Metadata, selector: str | None) -> bool:
    """Comma-joined ``key=value``, ``key in (...)`` and ``key notin (...)`` clauses: what the sweep and the prune send.

    ``notin`` matches an object without the label, as the API server's does.
    """
    labels = metadata.get("labels")
    present = labels if isinstance(labels, dict) else {}
    for clause in re.split(r",(?![^(]*\))", selector or ""):
        if not clause.strip():
            continue
        if found := re.fullmatch(r"\s*(\S+)\s+(in|notin)\s+\((.*)\)\s*", clause):
            key, op, values = found.groups()
            if (present.get(key) in {v.strip() for v in values.split(",")}) != (op == "in"):
                return False
            continue
        key, _, value = clause.partition("=")
        if present.get(key.strip()) != value.strip():
            return False
    return True


class FakeApi:
    """Stands in for kr8s's real Api for :func:`~kappy.apply.apply_and_prune` tests.

    Two pieces of surface, and both are there to reproduce something real.

    ``async_api_resources`` is what :func:`~kappy.apply.discover` reads, so a test can
    describe a kind exactly as an API server would -- including one whose
    singular is not the lowercased Kind, which is the case kr8s' own lookup
    cannot resolve at all.

    ``call_api`` answers what the engine sends: a GET is a metadata LIST of the
    kind ``_resources`` serves at that url, filtered by its label selector, a
    PATCH an apply, a DELETE a prune. A url ``_resources`` does not serve is an
    ``AssertionError``, so a test cannot pass by listing nothing.
    """

    namespace = "default"

    def __init__(
        self,
        *,
        namespaced: bool = True,
        listed: list[ObjectKey] | None = None,
        resources: list[Resource] | None = None,
        extra_metadata: dict[str, Metadata] | None = None,
        deny: dict[str, int] | None = None,
        refusals: dict[str, list[kr8s.ServerError]] | None = None,
        list_seconds: float = 0.0,
        labels: dict[str, str] | None = None,
        api_versions: dict[str, str] | None = None,
    ) -> None:
        self.namespaced = namespaced
        # How long each LIST takes. A test of how many run at once needs them to overlap.
        self._list_seconds = list_seconds
        self.in_flight = 0
        self.most_in_flight = 0
        # Kinds whose LIST answers an error rather than a list, by status, for
        # the sweep and the prune alike: 403 for RBAC that covers writing a
        # kind but not listing it, 405 for the built-in kinds that have no list
        # verb at all.
        self._deny = deny or {}
        # Errors a kind's metadata LIST raises, one per request, before it
        # answers: a 429 "storage is (re)initializing" that passes.
        self._refusals = {kind: list(errors) for kind, errors in (refusals or {}).items()}
        # Merged into a listed object's `metadata`, keyed by its name. What
        # the prune guards read -- `ownerReferences` and the unit label --
        # lives there and nowhere else. Its `labels` merge into *labels*.
        self._extra_metadata = extra_metadata or {}
        # (namespace, kind, name) triples "already on the cluster" before this
        # apply, each carrying *labels*: a prune lists only what its selector names.
        self._listed = listed or []
        # The apiVersion of a live object, by name, for a kind that two groups
        # serve. An object without one is in every group that serves its kind.
        self._api_versions = api_versions or {}
        # What the API server serves, in the shape `kappy.apply.discover` reads:
        # one entry per (Kind, groupVersion), carrying the plural and whether
        # the kind is namespaced. The default answers for the kind these tests
        # apply; a test about a hyphenated singular passes its own.
        self._resources: list[Resource] = (
            resources
            if resources is not None
            else [
                {
                    "version": "autoscaling.k8s.io/v1",
                    "kind": "VerticalPodAutoscaler",
                    "name": "verticalpodautoscalers",
                    "singularName": "verticalpodautoscaler",
                    "namespaced": namespaced,
                }
            ]
        )
        self.uncached_reads = 0
        self.deleted: list[ObjectKey] = []
        # Each DELETE's `propagationPolicy`, `None` when the request named none.
        self.propagation: list[str | None] = []
        self.patched: list[ObjectKey] = []
        self.managers: dict[str, str] = {}
        self.swept: list[str] = []
        # (params, headers) of every LIST, for a caller that cares how it asked.
        self.list_requests: list[tuple[dict[str, str], dict[str, str]]] = []
        # Every object "on the cluster", keyed as the prune scan keys them and
        # holding the metadata a sweep would return. An apply adds one; the
        # `listed` objects were there before this run.
        self.live: dict[ObjectKey, Metadata] = {}
        for ns, kind, name in self._listed:
            extra = dict(self._extra_metadata.get(name, {}))
            extra_labels = extra.pop("labels", {})
            seen: Metadata = {
                "name": name,
                "namespace": ns,
                "resourceVersion": "1",
                # A listed object stands for one a previous run applied, the
                # only kind a prune may delete. A test of the manager guard overrides it.
                "managedFields": [{"manager": "ekn"}],
                "labels": {**(labels or {}), **(extra_labels if isinstance(extra_labels, dict) else {})},
            }
            self.live[ObjectKey(ns or CLUSTER_SCOPED, kind, name)] = seen | extra

    @asynccontextmanager
    async def call_api(
        self,
        method: str,
        *,
        version: str | None = None,
        url: str | None = None,
        namespace: str | None = None,
        content: str | None = None,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> AsyncIterator[_FakeResponse]:
        if method == "GET":
            async with self._one_list():
                listed = self._metadata_list(version, url, params or {}, headers or {})
            yield _FakeResponse(listed)
            return
        if method == "DELETE":
            endpoint, _, name = (url or "").rpartition("/")
            key = ObjectKey(namespace or CLUSTER_SCOPED, self._kind_at(version, endpoint), name)
            self.deleted.append(key)
            self.propagation.append(json.loads(content or "{}").get("propagationPolicy"))
            self.live.pop(key, None)
            yield _FakeResponse({})
            return
        if method != "PATCH":
            raise AssertionError(f"FakeApi serves GET, PATCH and DELETE, not {method}")
        body = json.loads(content or "{}")
        key = ObjectKey(namespace or CLUSTER_SCOPED, body["kind"], body["metadata"]["name"])
        self.patched.append(key)
        # Which manager each object was applied as. SSA sends it as a query
        # parameter, so this is the only place a test can see it.
        self.managers[body["metadata"]["name"]] = (params or {}).get("fieldManager", "")
        # A real server answers an apply with the stored object, and only
        # *moves* the resourceVersion when the apply changed something. The
        # `--assume-unchanged` gate is exactly that behaviour, so a fake that
        # bumped on every apply would make the gate untestable.
        namespace_: str | None = body["metadata"].get("namespace")
        stored = self.live.setdefault(
            key,
            {
                "name": key[2],
                "namespace": namespace_,
                "resourceVersion": str(len(self.live) + 1),
            },
        )
        stored["labels"] = body["metadata"].get("labels", {})
        stored["managedFields"] = [{"manager": self.managers[body["metadata"]["name"]] or "ekn"}]
        yield _FakeResponse(body | {"metadata": body["metadata"] | {"resourceVersion": stored["resourceVersion"]}})

    @asynccontextmanager
    async def _one_list(self) -> AsyncIterator[None]:
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)
        try:
            if self._list_seconds:
                await anyio.sleep(self._list_seconds)
            yield
        finally:
            self.in_flight -= 1

    def as_api(self) -> Api:
        """This double where an ``Api`` is wanted. It implements the surface the engine touches, not all of ``Api``."""
        return cast("Api", self)

    def write(self, key: ObjectKey) -> None:
        """Somebody other than this apply wrote the object: a ``kubectl edit``.

        Only the resourceVersion moves, which is the whole of what the gate
        reads and the whole of what such an edit is guaranteed to leave.
        """
        self.live[key]["resourceVersion"] = f"{self.live[key]['resourceVersion']}0"

    def _metadata_list(
        self,
        version: str | None,
        url: str | None,
        params: dict[str, str],
        headers: dict[str, str],
    ) -> dict[str, JsonValue]:
        """One kind's ``ObjectMeta`` list, recording the request for a caller to check."""
        self.list_requests.append((dict(params), dict(headers)))
        kind = self._kind_at(version, url)
        self.swept.append(kind)
        if kind in self._deny:
            raise kr8s.ServerError(
                f"cannot list {kind}",
                response=httpx.Response(self._deny[kind], request=httpx.Request("GET", str(url))),
            )
        if refusals := self._refusals.get(kind):
            raise refusals.pop(0)
        selector = params.get("labelSelector")
        items: list[JsonValue] = [
            {"kind": "PartialObjectMetadata", "metadata": metadata}
            for (_ns, listed_kind, name), metadata in self.live.items()
            if listed_kind == kind
            and self._api_versions.get(name, version) == version
            and _selected(metadata, selector)
        ]
        return {"kind": "PartialObjectMetadataList", "items": items}

    def _kind_at(self, version: str | None, endpoint: str | None) -> str:
        kind = next((r["kind"] for r in self._resources if r["name"] == endpoint and r["version"] == version), None)
        if kind is None:
            raise AssertionError(f"FakeApi serves nothing at {version} {endpoint}: pass it in `resources`")
        return kind

    async def async_api_resources(self) -> list[Resource]:
        return self._resources

    async def async_api_resources_uncached(self) -> list[Resource]:
        self.uncached_reads += 1
        return self._resources
