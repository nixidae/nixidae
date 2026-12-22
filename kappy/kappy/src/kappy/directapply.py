"""The kr8s half of a converging apply: what :mod:`~kappy.converge` takes as callables.

:mod:`~kappy.converge` names its steps as Protocols and takes them injected, so every
decision it makes is testable without an API server. This module is the
other end of those seams -- the real ``Api``-backed implementations, and the
one entry point a caller converges a set through.

Split out rather than put in :mod:`~kappy.converge` so that module keeps no ``Api`` of its
own, and rather than put in :mod:`~kappy.apply` so the barrier apply and the converging
apply do not grow into each other. They answer different questions: :mod:`~kappy.apply`
applies a generation and prunes what it dropped, this converges a set.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

from .apply import (
    KindNotServedError,
    api_object_key,
    build_object,
    dry_runner,
    field_manager_for,
    resource_version,
    ssa_apply,
    with_environment_label,
)
from .converge import (
    DEFAULT_CONCURRENCY,
    DEFAULT_SETTLE_SECONDS,
    DEFAULT_WAIT_SECONDS,
    ConvergeReport,
    after_refs,
    converge_queue,
)
from .readiness import DEFAULT_READY_SECONDS

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from kr8s.asyncio import Api
    from kr8s.asyncio.objects import APIObject

    from .apply import ApplyCache, JsonValue, Manifest, ObjectKey
    from .converge import ApplyOne, DeleteOne, GateCheck, SkipCheck

_log = structlog.get_logger()

DELETE_TIMEOUT_SECONDS = 120.0
"""How long a recreate waits for the object to actually be gone.

Not unbounded. A finalizer that never runs would otherwise hold one worker
for the whole run with nothing saying why -- and a recreate is only reached
for an object this apply has already decided it must delete.
"""


def _applier(  # noqa: PLR0913 -- one caller, and each argument is a piece of what an apply writes
    api: Api,
    *,
    environment: str,
    field_manager: str,
    environment_label: str,
    unit_label: str,
    desired: dict[ObjectKey, type[APIObject]],
    unit_managers: Mapping[str, str] | None = None,
    cache: ApplyCache | None = None,
) -> ApplyOne:
    """The apply step, recording what it built into *desired* for the prune.

    Recorded after :func:`~kappy.apply.build_object` and **before** the apply, for two reasons.
    The key has to come from the built object -- a namespaced manifest that
    names no namespace resolves to the API's default namespace, and a key
    taken from the manifest would read ``none`` where the prune scan reads
    ``default``. And an object that never converges still belongs in the
    desired set: absence from it means "removed from the configuration",
    which is answered with a delete, and a failed apply is not a removal.
    """

    async def apply(spec: Manifest) -> APIObject:
        obj = await build_object(
            with_environment_label(spec, environment_label, environment),
            api,
        )
        desired[api_object_key(obj)] = type(obj)
        manager = field_manager_for(spec, default=field_manager, unit_managers=unit_managers, unit_label=unit_label)
        await ssa_apply(obj, field_manager=manager)
        if cache is not None:
            # After the apply and never before it. A recorded object that was
            # never sent is one this cache skips for ever.
            cache.record(spec, field_manager=manager, resource_version=resource_version(obj))
        return obj

    return apply


def _skipper(  # noqa: PLR0913 -- one caller, and each argument is part of what the skip has to reproduce
    api: Api,
    *,
    cache: ApplyCache,
    environment: str,
    field_manager: str,
    environment_label: str,
    unit_label: str,
    desired: dict[ObjectKey, type[APIObject]],
    unit_managers: Mapping[str, str] | None = None,
) -> SkipCheck:
    """The skip step: leave an object alone, and still call it desired.

    **The *desired* entry is the whole safety of this.** A prune deletes what
    the generation does not contain, and an object skipped because it is
    already correct is contained -- it is simply not sent. Without this line
    the first ``--assume-unchanged --prune`` run deletes almost everything.

    So a skipped object is still built. That is what resolves a namespaced
    manifest with no namespace to the API's default, which is what the prune
    scan reports and what the sweep saw, and it costs a request only for a
    kind nothing has discovered yet.

    **The cheap half of the cache's question first, with the build between
    them.** ``may_skip`` asks the file and the manifest and nothing else; only
    an object that could be skipped is then built, to ask where it lives.
    Building first would put a discovery request -- an *uncached* one, per
    attempt -- in front of every object whose CustomResourceDefinition this
    same run has not applied yet, which is the ordinary state of a bootstrap.
    """

    async def should_skip(spec: Manifest) -> bool:
        manager = field_manager_for(spec, default=field_manager, unit_managers=unit_managers, unit_label=unit_label)
        if not cache.may_skip(spec, field_manager=manager):
            return False
        try:
            obj = await build_object(with_environment_label(spec, environment_label, environment), api)
        except KindNotServedError:
            # Nothing of a kind the cluster does not serve can be skipped, and
            # `converge_queue` does not wrap this call: raising here kills the
            # whole run rather than one object. The apply step then raises the
            # same error, where `classify` answers RETRY and the next sweep
            # gets it -- which is the case `--converge` exists for, a
            # CustomResourceDefinition and a custom resource of its kind in
            # one run.
            return False
        key = api_object_key(obj)
        if not cache.unchanged(spec, field_manager=manager, key=key):
            return False
        desired[key] = type(obj)
        return True

    return should_skip


def _gater(api: Api) -> GateCheck:
    """The gate step: what an object is ``after`` that does not exist yet.

    Asked only of an object that does not exist itself. The annotation orders
    a creation; an object already on the cluster is updated whatever its
    dependencies are doing now.

    A kind the cluster does not serve yet, for the object, gates nothing:
    the apply raises the same :exc:`~kappy.apply.KindNotServedError`, which retries, and the
    gate is asked again on the next sweep. For a dependency it counts as
    missing, which it is.
    """

    async def gate(spec: Manifest) -> tuple[str, ...]:
        refs = after_refs(spec)
        if not refs:
            return ()
        try:
            obj = await build_object(spec, api)
        except KindNotServedError:
            return ()
        if await obj.async_exists():
            return ()
        missing: list[str] = []
        for ref in refs:
            metadata: dict[str, JsonValue] = {"name": ref.name}
            if ref.namespace is not None:
                metadata["namespace"] = ref.namespace
            try:
                dependency = await build_object(
                    {"apiVersion": ref.api_version, "kind": ref.kind, "metadata": metadata},
                    api,
                )
            except KindNotServedError:
                missing.append(ref.describe())
                continue
            if not await dependency.async_exists():
                missing.append(ref.describe())
        return tuple(missing)

    return gate


def _deleter(api: Api) -> DeleteOne:
    """A delete that does not return until the object is gone.

    :class:`~kappy.converge.DeleteOne` requires this, and the requirement is not pedantry: a delete
    that returns while the object still exists lets the recreate's apply race
    it, and the ``409 AlreadyExists`` that follows reads as an ordinary
    conflict. Waiting here is what keeps that failure from being reported as
    a slow barrier somewhere else.
    """

    async def delete(spec: Manifest) -> None:
        obj = await build_object(spec, api)
        await obj.async_delete()
        try:
            # kr8s' own watch-based wait, not a poll: it returns as soon as the
            # object is gone and issues no request in between. `"delete"` is a
            # condition kr8s handles specially -- a `NotFoundError` on the
            # first refresh is the success case.
            await obj.async_wait(["delete"], timeout=DELETE_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            metadata = spec.get("metadata")
            name = metadata.get("name") if isinstance(metadata, dict) else None
            msg = (
                f"{spec.get('kind')}/{name} still exists {DELETE_TIMEOUT_SECONDS:.0f}s after being deleted, "
                f"most likely a finalizer. Re-applying now would race the delete."
            )
            raise TimeoutError(msg) from exc

    return delete


async def converge_direct(  # noqa: PLR0913 -- one caller, and each argument is a knob `ekn kubeapply` exposes
    objects: Sequence[Manifest],
    *,
    api: Api,
    environment: str,
    resource_priority: Mapping[str, int] | None = None,
    field_manager: str,
    environment_label: str,
    unit_label: str,
    concurrency: int = DEFAULT_CONCURRENCY,
    settle_seconds: float = DEFAULT_SETTLE_SECONDS,
    wait_seconds: float = DEFAULT_WAIT_SECONDS,
    ready_seconds: float = DEFAULT_READY_SECONDS,
    allow_recreate: bool = False,
    unit_managers: Mapping[str, str] | None = None,
    cache: ApplyCache | None = None,
) -> tuple[ConvergeReport, dict[ObjectKey, type[APIObject]]]:
    """Apply *objects* until the cluster stops changing, or until it stops
    making progress.

    Returns the report and the desired set this run produced, which is what
    :func:`~kappy.apply.prune_generation` needs to delete what the configuration dropped.

    Every object is stamped with *environment_label*, exactly as
    :func:`~kappy.apply.apply_and_prune` stamps it, so a converging run and a barrier run leave
    the same cluster state and the same prune scope.

    *cache* is ``ekn.fastcache``. It records every successful apply, and skips
    an object only when the operator asked for it -- see ``_skipper``.
    """
    _log.info(
        "converging",
        objects=len(objects),
        concurrency=concurrency,
        settle=settle_seconds,
        recreate=allow_recreate,
    )
    desired: dict[ObjectKey, type[APIObject]] = {}
    report = await converge_queue(
        objects,
        apply=_applier(
            api,
            environment=environment,
            field_manager=field_manager,
            environment_label=environment_label,
            unit_label=unit_label,
            desired=desired,
            unit_managers=unit_managers,
            cache=cache,
        ),
        should_skip=_skipper(
            api,
            cache=cache,
            environment=environment,
            field_manager=field_manager,
            environment_label=environment_label,
            unit_label=unit_label,
            desired=desired,
            unit_managers=unit_managers,
        )
        if cache is not None and cache.assume_unchanged
        else None,
        gate=_gater(api),
        dry_run=dry_runner(api, field_manager=field_manager),
        # Always: an object may opt in to a recreate (RECREATE_ANNOTATION)
        # where the run does not; `_recreate` decides.
        delete=_deleter(api),
        resource_priority=resource_priority,
        concurrency=concurrency,
        settle_seconds=settle_seconds,
        wait_seconds=wait_seconds,
        ready_seconds=ready_seconds,
        allow_recreate=allow_recreate,
    )
    return report, desired


def report_failures(report: ConvergeReport) -> None:
    """Print what did not converge, worst first.

    One line per object and then its diagnosis, rather than a traceback: a
    converging run reaches the end with several independent failures, and a
    traceback shows one of them.
    """
    _log.info("converged", applied=report.applied, skipped=report.skipped, failed=len(report.failures))
    for failure in report.failures:
        namespace, kind, name = failure.key
        _log.error(
            "did not converge",
            kind=kind,
            namespace=namespace,
            name=name,
            disposition=failure.disposition.name,
            attempts=failure.attempts,
            error=failure.error,
        )


__all__ = ["converge_direct", "report_failures"]
