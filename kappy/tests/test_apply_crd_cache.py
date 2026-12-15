"""A CRD is recorded in the apply cache only once it is Established.

nixidae/nixidae#1447: a run that died during the wait had already recorded
the CRD, so the next run skipped it as unchanged, skipped the wait with it,
and applied custom resources against a CRD that was not served yet.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

import pytest
from conventions import apply_and_prune

from kappy import apply
from kappy.apply import Resource
from kappy.testing import FakeApi

if TYPE_CHECKING:
    from kappy.apply import Manifest, ObjectKey

CRD_RESOURCE: Final[Resource] = {
    "version": "apiextensions.k8s.io/v1",
    "kind": "CustomResourceDefinition",
    "name": "customresourcedefinitions",
    "singularName": "customresourcedefinition",
    "namespaced": False,
}
CRD: Final[dict[str, Any]] = {
    "apiVersion": "apiextensions.k8s.io/v1",
    "kind": "CustomResourceDefinition",
    "metadata": {"name": "widgets.example.com"},
}


class RecordingCache:
    assume_unchanged = False

    def __init__(self) -> None:
        self.recorded: list[str] = []

    def may_skip(self, spec: Manifest, *, field_manager: str) -> bool:
        return False

    def unchanged(self, spec: Manifest, *, field_manager: str, key: ObjectKey) -> bool:
        return False

    def record(self, spec: Manifest, *, field_manager: str, resource_version: str | None) -> None:
        metadata = spec["metadata"]
        assert isinstance(metadata, dict)
        self.recorded.append(str(metadata["name"]))


async def test_a_crd_that_never_establishes_is_not_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(_crd: object, seconds: float) -> None:
        raise TimeoutError(f"did not become Established within {seconds}s")

    monkeypatch.setattr(apply, "_wait_established", never)
    cache = RecordingCache()
    api = FakeApi(resources=[CRD_RESOURCE])

    with pytest.raises(TimeoutError):
        await apply_and_prune([CRD], api=api.as_api(), environment="disc", cache=cache)

    assert cache.recorded == []


async def test_an_established_crd_is_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    async def established(_crd: object, _seconds: float) -> None:
        return None

    monkeypatch.setattr(apply, "_wait_established", established)
    cache = RecordingCache()
    api = FakeApi(resources=[CRD_RESOURCE])

    await apply_and_prune([CRD], api=api.as_api(), environment="disc", cache=cache)

    assert cache.recorded == ["widgets.example.com"]
