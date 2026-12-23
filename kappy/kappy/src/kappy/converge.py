"""Applying a whole generated set without stopping at the first failure.

:func:`~kappy.apply.apply_and_prune` walks barriers and lets the first :func:`~kappy.apply.apply_one` that raises
abort the run. For a narrow ``--target`` slice that is right: the failure is
almost always the whole story. For a whole-cluster apply it is the worst
outcome available, because the run stops half applied and says nothing at
all about the half it never reached.

This converges instead. Within a barrier it applies every object, collects
the failures rather than raising, and retries the ones the cluster has
merely not caught up with. It gives up on a barrier when nothing has
succeeded for a while, and it reports every object that never applied.

The classification is the whole design. "Retry with backoff" without one
spends the settle window re-sending a schema error, and reports a clear
failure slowly instead of quickly. Issue nixidae/nixidae#450.
"""

from __future__ import annotations

import enum
import json
from collections import Counter
from dataclasses import dataclass, field, replace
from http import HTTPStatus
from typing import TYPE_CHECKING, Protocol

import anyio
import kr8s
import structlog

# `Manifest` is a runtime import, not a type-only one: the memory object
# stream is parameterised with it, and that subscript is evaluated.
from .apply import (
    DEFAULT_BARRIER_PRIORITY,
    JsonValue,
    KindNotServedError,
    Manifest,
    ObjectKey,
    describe,
    object_key,
    raw_metadata,
    retry_after_seconds,
    wait_before_retrying,
    wait_object_effective,
)
from .readiness import (
    DEFAULT_READY_SECONDS,
    PROBE_ANNOTATION,
    NotEffectiveError,
    UnusableProbeError,
    check,
    probe_of,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence

    from anyio.streams.memory import MemoryObjectReceiveStream
    from kr8s.asyncio.objects import APIObject

    from .readiness import DryRun, Probe

_log = structlog.get_logger()

DEFAULT_SETTLE_SECONDS = 60.0
"""How long a barrier may make no progress before this gives up on it."""

DEFAULT_CONCURRENCY = 8
"""How many objects are applied at once.

Also the width of the ordering window. Workers pull from a queue sorted by
Helm order, so this many adjacent objects are attempted together and the
ordering holds only between windows, not inside one. See :func:`converge_queue`.
"""

RECREATE_DENY_KINDS = frozenset(
    {
        "PersistentVolumeClaim",
        "Secret",
        "Namespace",
        "CustomResourceDefinition",
    },
)
"""Kinds that ``--allow-recreate`` never deletes, whatever the API server says.

Each one loses data that no re-apply brings back: a PVC's volume, a Secret
whose value was seeded once, everything in a Namespace, and every custom
object a CRD serves. An immutable-field error on one of these is a fault to
report, not a delete to perform.
"""

RECREATE_OPT_OUT_ANNOTATION = "kappy.dev/no-recreate"
"""Set on an object to keep ``--allow-recreate`` away from it by name."""

RECREATE_ANNOTATION = "kappy.dev/recreate"
"""``"true"`` on an object: recreate it on an immutable-field change without
``--allow-recreate``. For an object whose author knows a delete costs nothing,
such as a Job whose template moves with every release. :func:`may_recreate` still
decides, so it reaches no denied kind and loses to the opt-out."""

AFTER_ANNOTATION = "kappy.dev/after"
"""Objects that must exist before this one is created, as a JSON list.

Each entry is ``{"apiVersion", "kind", "namespace", "name"}``, ``namespace``
null for a cluster-scoped object. easykubenix renders it from ``ekn.after``.

For what the API server accepts and a controller then abandons. Retrying
covers what the API server refuses; it cannot see a CloudNativePG Cluster
that was accepted before its role's password Secret existed, recorded the
role as ``cannotReconcile``, and never looked again (measured on
solid-kubernetes' vivlab, T4086). Holding the Cluster until the Secret
exists is the fix, and naming the dependency is the only way to know it.

On creation only: an object that already exists is never held, so a
dependency that goes away later cannot block an update.
"""

DEFAULT_WAIT_SECONDS = 900.0
"""How long objects may wait for what they are ``after`` before this gives up.

Minutes, not the settle window's seconds. On a fresh vivlab cluster the
Secret above appeared about ten minutes into the first apply, behind the
CNI, External Secrets' images and its webhook.
"""


class Disposition(enum.Enum):
    """What to do with an object the API server refused."""

    RETRY = "retry"
    RECREATE = "recreate"
    TERMINAL = "terminal"


@dataclass(frozen=True)
class Cause:
    """One ``Status.details.causes`` entry: which field, and what about it."""

    reason: str
    field_path: str
    message: str


@dataclass(frozen=True)
class Diagnosis:
    """A failed apply, as much of it as the API server was willing to say."""

    message: str
    status_code: int | None = None
    reason: str | None = None
    causes: tuple[Cause, ...] = ()
    retry_after: float | None = None

    def summary(self) -> str:
        """One line for the report, with the field path if there is one.

        The field path is what turns "Deployment/web is invalid" into
        something a person can act on without going back to the cluster.
        """
        fields = ", ".join(cause.field_path for cause in self.causes if cause.field_path)
        parts = [self.message]
        if self.reason:
            parts.append(f"reason={self.reason}")
        if fields:
            parts.append(f"field={fields}")
        return " ".join(parts)


@dataclass(frozen=True)
class Failure:
    """One object that did not apply, and everything known about why."""

    key: ObjectKey
    disposition: Disposition
    error: str
    diagnosis: Diagnosis | None = None
    attempts: int = 1


@dataclass(frozen=True)
class ConvergeReport:
    """What a run did, and what it could not do.

    ``failures`` is the interface. A converging run reports partial success by
    design, so its caller has nothing else to decide an exit code from.
    """

    applied: int
    skipped: int
    failures: list[Failure]

    @property
    def ok(self) -> bool:
        return not self.failures


def sort_for_apply(specs: Iterable[Manifest], resource_priority: Mapping[str, int]) -> list[Manifest]:
    """Objects in the order Helm would install them.

    The same numbers :func:`~kappy.apply.barriers` groups by, flattened into one queue: a kind
    with a lower number comes first, and a kind nobody numbered sorts at
    :data:`~kappy.apply.DEFAULT_BARRIER_PRIORITY`, which is deliberately not last. See that
    constant in ``apply.py`` for the six minutes of stalled apply that bought
    the rule.

    Stable, so objects of one kind keep the order the render gave them.
    """
    return sorted(specs, key=lambda spec: priority_of(spec, resource_priority))


def priority_of(spec: Manifest, resource_priority: Mapping[str, int]) -> int:
    """Where *spec* sorts: its kind's number, or :data:`~kappy.apply.DEFAULT_BARRIER_PRIORITY`."""
    return resource_priority.get(object_key(spec).kind, DEFAULT_BARRIER_PRIORITY)


class ApplyOne(Protocol):
    """The "put this object on the cluster" step, as this loop needs it.

    A callable rather than an ``Api``, because almost every decision here is
    made from what the call *raises*. A test scripts the exceptions directly
    and needs no API server, fake or otherwise, to reach the branch it is
    about.

    The object it returns matters for one case, and only one: an apply that
    succeeded against an object that is being deleted. See
    ``_applied_but_terminating``.
    """

    def __call__(self, spec: Manifest, /) -> Awaitable[APIObject]: ...


class SkipCheck(Protocol):
    """Decide whether an object is already what it should be.

    Injected, because reading live state has two shapes whose costs differ by
    more than an order of magnitude -- one LIST per kind against one GET per
    object -- and the choice belongs to whoever owns the ``Api``. ``fastcache``
    builds the one ``ekn kubeapply --assume-unchanged`` uses; ``livestate`` holds
    the decision made from live state instead.
    """

    def __call__(self, spec: Manifest, /) -> Awaitable[bool]: ...


class GateCheck(Protocol):
    """Name what an object is still waiting for, or nothing.

    The dependencies an object declares in :data:`AFTER_ANNOTATION` that do not
    exist yet, as ``Kind/namespace/name`` strings; empty when the object may be
    applied, including when it exists already. Injected, like :class:`SkipCheck`,
    because only the caller holds an ``Api`` to ask.
    """

    def __call__(self, spec: Manifest, /) -> Awaitable[tuple[str, ...]]: ...


class DeleteOne(Protocol):
    """Delete an object, so that ``--allow-recreate`` can apply it again.

    **It must not return until the object is gone.** A delete that returns
    when the API server has accepted it races the apply that follows: the
    create can reach the API server first and come back ``409 AlreadyExists``.
    That classifies as RETRY and converges eventually, so the defect shows
    up as a slow barrier and a confusing log rather than as an error.

    Foreground propagation plus a poll until the GET is a 404 is what the
    contract asks for. ``_recreate`` names the race if it happens anyway,
    because a contract nothing checks is a comment.
    """

    def __call__(self, spec: Manifest, /) -> Awaitable[None]: ...


_RETRY_STATUSES = frozenset(
    {
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.INTERNAL_SERVER_ERROR,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
        HTTPStatus.GATEWAY_TIMEOUT,
    },
)
"""Statuses that mean "the cluster has not caught up yet", so try again.

``404`` covers the two orderings this apply cannot fix by sorting: a custom
kind whose CRD is in an earlier barrier and not yet served, and an object
whose Namespace is in this apply too. Barriers order by kind, not by
dependency, so both are ordinary rather than exceptional.

``409`` is here rather than behind a ``force=True`` retry. :func:`~kappy.apply.ssa_apply` already
forces every apply (``apply.py:153``, unchanged since 2026-08-10), so a
server-side apply never conflicts on field ownership -- it takes the field.
A ``409`` that reaches this point therefore means something else, most often a
Namespace that is terminating, and re-sending is the only useful answer to
that.

``500`` is where a failing admission webhook lands: the API server reports the
webhook's refusal as its own error, and a webhook whose backing Deployment
is still starting is exactly the "not caught up" case.
"""


def _status_code(exc: kr8s.ServerError) -> int | None:
    response = exc.response
    return None if response is None else response.status_code


IMMUTABLE_PHRASES = (
    "immutable",
    "may not be changed",
    "may not change once set",
)
"""How the API server says "this cannot change", in the words it uses.

Three wordings, all measured against a live cluster rather than guessed::

    Job         spec.template     ": field is immutable"
    Service     spec.clusterIPs   ": may not change once set"

``may not change once set`` is not ``may not be changed``, and a table that
carries only the second misses every Service -- 57 of them in one render.
"""

FORBIDDEN_UPDATE_PHRASE = "updates to"
"""What makes a ``FieldValueForbidden`` an immutability error rather than a
schema one.

The StatefulSet case says ``updates to statefulset spec for fields other than 'replicas', ... are forbidden``, and contains neither phrase above.

**Narrower than "every FieldValueForbidden".** That reason also covers a
field that may not be set at all, which is a configuration error: the answer
is to fix the manifest, not to delete the object. A recreate is a delete, so
the two mistakes are not symmetric -- missing an immutability error reports
it as terminal with the server's own message, and inventing one destroys
data. This errs at the safe end deliberately.
"""

NAMESPACE_TERMINATING_REASON = "NamespaceTerminating"
"""The ``causes[].reason`` on the one ``403`` that is worth retrying.

Captured on Kubernetes 1.36: ``configmaps "after-term" is forbidden: unable to create new content in namespace ekn-term because it is being terminated``,
with ``field: metadata.namespace``.
"""


def diagnose(exc: BaseException) -> Diagnosis:
    """Everything a failed apply can be asked, pulled out of its ``Status``.

    A Kubernetes failure carries far more than the sentence ``str(exc)``
    returns, and a converging run is exactly where the rest earns its keep:
    the report is the only interface, and "Deployment/web failed" without a
    field path sends a person back to the cluster to ask again.

    Four things come out of the body that the message does not have:

    ``reason`` is the machine-readable ``Status.reason`` -- ``Invalid``,
    ``Forbidden``, ``AlreadyExists``, ``Timeout`` -- which is stable across
    versions in a way the prose is not.

    ``causes[].field`` is the JSON path of the offending field. For a rejected
    manifest it is the single most useful fact available, and nothing else
    reports it.

    ``causes[].reason`` is ``FieldValueInvalid``, ``FieldValueForbidden``,
    ``FieldValueRequired`` and so on, which is how an immutable StatefulSet
    update is recognised at all -- its message says nothing telling.

    ``retryAfterSeconds`` is the server stating how long to wait. It is sent
    with 429 and with a 503 from a ``Timeout``/``ServerTimeout``, and honouring
    it beats guessing at a backoff curve.
    """
    if not isinstance(exc, kr8s.ServerError):
        return Diagnosis(message=str(exc))
    response = exc.response
    if response is None:
        return Diagnosis(message=str(exc))
    body: JsonValue
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return Diagnosis(message=str(exc), status_code=response.status_code)
    details = body.get("details")
    details_dict = details if isinstance(details, dict) else {}
    listed = details_dict.get("causes")
    causes = tuple(
        Cause(
            reason=str(cause.get("reason", "")),
            field_path=str(cause.get("field", "")),
            message=str(cause.get("message", "")),
        )
        for cause in (listed if isinstance(listed, list) else [])
        if isinstance(cause, dict)
    )
    return Diagnosis(
        message=str(exc),
        status_code=response.status_code,
        reason=str(body.get("reason", "")) or None,
        causes=causes,
        retry_after=retry_after_seconds(exc),
    )


def _is_immutable_error(diagnosis: Diagnosis) -> bool:
    """True for the 422 that means "this field cannot be changed".

    The case that forces this rung to exist is a completed Job:
    ``spec.template`` is immutable, so every apply after the first fails for
    ever and a converging run can never reach a clean queue.

    Three shapes, all captured from a live API server rather than guessed --
    a Job, a Service and a StatefulSet. The third carries no phrase at all
    and is recognised by its cause reason instead. See :data:`IMMUTABLE_PHRASES`
    and :data:`FORBIDDEN_UPDATE_PHRASE`, which says why that check is narrow.
    """
    for reason, message in [("", diagnosis.message), *((c.reason, c.message) for c in diagnosis.causes)]:
        if any(phrase in message for phrase in IMMUTABLE_PHRASES):
            return True
        if reason == "FieldValueForbidden" and FORBIDDEN_UPDATE_PHRASE in message:
            return True
    return False


def _applied_but_terminating(applied: APIObject) -> Diagnosis | None:
    """The diagnosis for an apply that **succeeded and did not converge**.

    Applying an object that is being deleted returns 200 with a ``Warning:``
    header, not an error. Measured on Kubernetes 1.36 against a namespace in
    ``phase=Terminating``: ``serverside-applied``, exit 0, and the namespace
    still goes away.

    The ladder cannot catch this, because nothing failed. Counting it as
    applied produces a run that cannot finish and cannot say why: a worker
    applies Namespace X and it "succeeds", so it is never retried; X finishes
    terminating; a worker applies an object in X, gets 404, and retries for
    the whole settle window; nothing ever re-applies X. The run ends non-zero
    blaming the object, and the real cause -- a successful apply that was
    undone -- appears nowhere.

    Read from ``metadata.deletionTimestamp`` rather than from the ``Warning:``
    header the API server also sends: the field is the state, the header is a
    message about it. :func:`~kappy.apply.ssa_apply` already assigns ``obj.raw = result``, so this
    costs no extra request.

    Re-applying is inert rather than harmful -- three controlled runs on the
    same terminating namespace (never re-applied, re-applied once, re-applied
    every 5s) all finished in 10-11s -- so the object goes back on the retry
    queue and the ordinary backoff spaces the attempts.
    """
    stamp = raw_metadata(applied).get("deletionTimestamp")
    if not stamp:
        return None
    return Diagnosis(
        message=f"the apply succeeded, but the object is being deleted (deletionTimestamp {stamp})",
        reason="Terminating",
        causes=(Cause(reason="Terminating", field_path="metadata.deletionTimestamp", message=str(stamp)),),
    )


def _blocked_by_a_terminating_namespace(diagnosis: Diagnosis) -> bool:
    """True for the one ``403`` that waiting fixes.

    Matched on ``causes[].reason``, which the API server sets to
    ``NamespaceTerminating``, rather than on the message. Every other ``403``
    stays TERMINAL: an RBAC denial retried for the whole settle window is a
    slow failure, which is what the ladder exists to avoid.
    """
    return any(cause.reason == NAMESPACE_TERMINATING_REASON for cause in diagnosis.causes)


def classify(exc: BaseException) -> Disposition:
    """What a failed apply means, and therefore what to do about it.

    ``403`` and a non-immutable ``422`` are terminal on purpose. An RBAC
    refusal and a schema error do not become true by waiting, and retrying
    either for the whole settle window turns a clear failure into a slow
    one -- which is the failure mode this classification exists to prevent.

    One ``403`` is retryable: a namespace that is terminating. Captured on
    Kubernetes 1.36, applying into a namespace mid-deletion answers ``403 Forbidden`` with cause reason ``NamespaceTerminating``. It is retryable
    because the namespace finishes terminating and this run recreates it --
    it is in the desired set. Pruning makes the case ordinary rather than
    exceptional: prune deletes namespaces while applies are still in flight.
    The discriminator is the machine-readable cause reason, not the wording.

    :exc:`~kappy.apply.KindNotServedError` is checked first, and it is not an HTTP error at all.
    Discovery answers 200 and lacks the kind, so the apply never reaches a
    PATCH and no status code exists to classify. Left to the fall-through it
    lands on TERMINAL -- which would make the single most common retryable
    condition of a 188-CRD converge the one thing never retried, while its
    own message says a CRD "has to be applied first".
    """
    if isinstance(exc, KindNotServedError):
        return Disposition.RETRY
    if isinstance(exc, kr8s.ServerError):
        status = _status_code(exc)
        if status == HTTPStatus.UNPROCESSABLE_ENTITY:
            return Disposition.RECREATE if _is_immutable_error(diagnose(exc)) else Disposition.TERMINAL
        if status == HTTPStatus.FORBIDDEN:
            return Disposition.RETRY if _blocked_by_a_terminating_namespace(diagnose(exc)) else Disposition.TERMINAL
        if status in _RETRY_STATUSES:
            return Disposition.RETRY
        if status is None:
            # kr8s builds a ServerError with no response for a transport
            # failure, which is a webhook or an API server that is not
            # answering rather than one that refused.
            return Disposition.RETRY
        return Disposition.TERMINAL
    if isinstance(exc, TimeoutError | ConnectionError | OSError):
        return Disposition.RETRY
    return Disposition.TERMINAL


def _keeps_its_volumes(spec: Manifest) -> bool:
    """True when deleting this StatefulSet is known not to delete its volumes.

    A StatefulSet with ``volumeClaimTemplates`` owns PersistentVolumeClaims,
    and ``persistentVolumeClaimRetentionPolicy.whenDeleted`` decides what
    happens to them. The API default is ``Retain``, so a recreate loses nothing
    today -- but it is a default, and a chart bump can set ``Delete`` without
    anyone reading the diff. Measured on one live cluster: 3 of 5
    StatefulSets declare volume claim templates and one states a policy.

    So this asks for the policy to be written down rather than inferred. An
    explicit ``Retain`` allows the recreate; anything else, including saying
    nothing, refuses it.
    """
    spec_value = spec.get("spec") or {}
    if not isinstance(spec_value, dict):
        return True
    templates = spec_value.get("volumeClaimTemplates")
    if not isinstance(templates, list) or not templates:
        return True
    policy = spec_value.get("persistentVolumeClaimRetentionPolicy") or {}
    if not isinstance(policy, dict):
        return False
    return policy.get("whenDeleted") == "Retain"


def _why_not_recreated(spec: Manifest) -> str:
    """The refusal, in terms of what the operator can do about it."""
    _, kind, _ = object_key(spec)
    if kind in RECREATE_DENY_KINDS:
        return f"immutable, and a {kind} is never recreated because the delete loses data"
    if kind == "StatefulSet" and not _keeps_its_volumes(spec):
        return (
            "immutable, and this StatefulSet has volumeClaimTemplates with no explicit "
            "spec.persistentVolumeClaimRetentionPolicy.whenDeleted = Retain, so a recreate "
            "may delete its PersistentVolumeClaims"
        )
    return "immutable, and this object carries " + RECREATE_OPT_OUT_ANNOTATION


def _annotations(spec: Manifest) -> Mapping[str, object]:
    metadata_value = spec.get("metadata") or {}
    metadata = metadata_value if isinstance(metadata_value, dict) else {}
    annotations_value = metadata.get("annotations") or {}
    return annotations_value if isinstance(annotations_value, dict) else {}


def _opts_in(spec: Manifest) -> bool:
    return _annotations(spec).get(RECREATE_ANNOTATION) == "true"


def may_recreate(spec: Manifest) -> bool:
    """True when a recreate is allowed to delete this object first."""
    _, kind, _ = object_key(spec)
    if kind in RECREATE_DENY_KINDS:
        return False
    if kind == "StatefulSet" and not _keeps_its_volumes(spec):
        return False
    return RECREATE_OPT_OUT_ANNOTATION not in _annotations(spec)


@dataclass(frozen=True)
class AfterRef:
    """One object another one is ``after`` (see :data:`AFTER_ANNOTATION`)."""

    api_version: str
    kind: str
    namespace: str | None
    name: str

    def describe(self) -> str:
        return f"{self.kind}/{self.namespace}/{self.name}" if self.namespace else f"{self.kind}/{self.name}"


def after_refs(spec: Manifest) -> tuple[AfterRef, ...]:
    """What *spec* declares it is ``after``; empty when it declares nothing.

    Raises ``ValueError`` naming the problem when the annotation is not a JSON
    list of ``{"apiVersion", "kind", "namespace", "name"}`` objects.
    """
    metadata_value = spec.get("metadata") or {}
    metadata = metadata_value if isinstance(metadata_value, dict) else {}
    annotations_value = metadata.get("annotations") or {}
    annotations = annotations_value if isinstance(annotations_value, dict) else {}
    raw = annotations.get(AFTER_ANNOTATION)
    if raw is None:
        return ()
    if not isinstance(raw, str):
        msg = "is not a string"
        raise ValueError(msg)
    try:
        entries: JsonValue = json.loads(raw)
    except json.JSONDecodeError as exc:
        msg = f"is not JSON: {exc}"
        raise ValueError(msg) from exc
    if not isinstance(entries, list):
        msg = "is not a JSON list"
        raise ValueError(msg)
    refs: list[AfterRef] = []
    for entry in entries:
        if not isinstance(entry, dict):
            msg = f"entry {entry!r} is not an object"
            raise ValueError(msg)
        api_version, kind, namespace, name = (
            entry.get("apiVersion"),
            entry.get("kind"),
            entry.get("namespace"),
            entry.get("name"),
        )
        if not (isinstance(api_version, str) and isinstance(kind, str) and isinstance(name, str)):
            msg = f"entry {entry!r} needs apiVersion, kind and name as strings"
            raise ValueError(msg)
        if namespace is not None and not isinstance(namespace, str):
            msg = f"entry {entry!r} has a namespace that is not a string"
            raise ValueError(msg)
        refs.append(AfterRef(api_version, kind, namespace, name))
    return tuple(refs)


def settled(last_progress: float, now: float, settle_seconds: float) -> bool:
    """True when the barrier has stopped making progress.

    **"No progress for N seconds", and not "N seconds after the clean queue
    emptied."** A barrier where an operator is slowly coming up is making
    progress, and a deadline measured from the moment the queue emptied cuts
    it off while it is still working. *last_progress* moves on every
    successful apply.

    One function, because which of the two readings is right is a product
    decision that is still open on issue #28. Changing it changes here.
    """
    return now - last_progress >= settle_seconds


class Effect(enum.Enum):
    """Where a probed object is on its way to being in effect."""

    UNSENT = "unsent"
    """Not yet applied, nor found unchanged, in this run."""
    PROBING = "probing"
    """On the cluster; its probe has not passed yet."""
    EFFECTIVE = "effective"
    FAILED = "failed"
    """Will not come into effect in this run. ``Probed.verdict`` says why."""


@dataclass
class Probed:
    """An object that carries a probe, and what this run knows of its effect.

    It holds every object of a later priority (see :func:`holder`). Lives for the
    whole run, not one sweep: the probe passes between sweeps.
    """

    key: ObjectKey
    priority: int
    probe: Probe | None
    """None when the annotation does not parse; then ``effect`` is FAILED."""
    effect: Effect = Effect.UNSENT
    since: float | None = None
    """When it reached the cluster: where ``ready_seconds`` counts from."""
    verdict: str = "has not been applied yet"
    """Why it is not in effect: the last probe's answer, or the failure."""

    def fail(self, verdict: str) -> None:
        self.effect = Effect.FAILED
        self.verdict = verdict


def probed_objects(specs: Iterable[Manifest], resource_priority: Mapping[str, int]) -> dict[ObjectKey, Probed]:
    """Every object in *specs* that carries :data:`~kappy.readiness.PROBE_ANNOTATION`.

    One whose annotation does not parse is FAILED from the start: the render
    is wrong, and its dependents must not go out as if nothing held them.
    """
    found: dict[ObjectKey, Probed] = {}
    for spec in specs:
        key = object_key(spec)
        try:
            probe = probe_of(spec)
        except ValueError as exc:
            found[key] = Probed(key, priority_of(spec, resource_priority), None)
            found[key].fail(f"has a malformed {PROBE_ANNOTATION}: {exc}")
            continue
        if probe is not None:
            found[key] = Probed(key, priority_of(spec, resource_priority), probe)
    return found


def holder(probed: Iterable[Probed], priority: int) -> Probed | None:
    """The probed object that holds an object of *priority*, if any.

    The first one, by priority, that sorts strictly before *priority* and is
    not in effect. Strictly: objects of one priority go out together, as a
    barrier's do. A holder that FAILED holds for good: its dependents fail.

    By priority and not by name, because admission is cross-cutting: a
    policy acts on every later object, and none of them names it.
    """
    holding = [item for item in probed if item.priority < priority and item.effect is not Effect.EFFECTIVE]
    return min(holding, key=lambda item: item.priority, default=None)


async def _confirm(
    item: Probed,
    dry_run: DryRun,
    *,
    now: Callable[[], float],
    ready_seconds: float,
) -> None:
    """Probe one PROBING object once, and move it on."""
    if item.probe is None or item.since is None:
        msg = f"{describe(item.key)} is probed before it reached the cluster"
        raise RuntimeError(msg)
    try:
        verdict = await check(item.probe, dry_run)
    except UnusableProbeError as exc:
        item.fail(f"has a probe that cannot answer: {exc}")
        return
    if verdict is None:
        item.effect = Effect.EFFECTIVE
        _log.info("in effect", object=describe(item.key), seconds=f"{now() - item.since:.1f}")
        return
    item.verdict = f"probe {item.probe.describe()}: {verdict}"
    if now() - item.since >= ready_seconds:
        item.fail(f"did not come into effect within {ready_seconds:.0f}s: {item.verdict}")


@dataclass
class _Pass:
    """What one sweep of the queue accumulated, shared by its workers."""

    lock: anyio.Lock
    last_progress: float
    applied: int = 0
    skipped: int = 0
    retry: list[Manifest] = field(default_factory=list[Manifest])
    waiting: list[Manifest] = field(default_factory=list[Manifest])
    """Objects held back because something they are ``after`` is missing.

    Never sent to the API server, and never progress: the settle timer
    ignores them, and ``wait_seconds`` bounds them instead. Objects a probed
    object holds never reach a sweep, so they are not here.
    """
    landed: set[ObjectKey] = field(default_factory=set[ObjectKey])
    """Objects now on the cluster as rendered: applied, recreated or unchanged."""
    terminal: dict[ObjectKey, Failure] = field(default_factory=dict[ObjectKey, Failure])
    last_error: dict[ObjectKey, str] = field(default_factory=dict[ObjectKey, str])
    diagnoses: dict[ObjectKey, Diagnosis] = field(default_factory=dict[ObjectKey, Diagnosis])
    retry_after: float | None = None
    """The longest ``retryAfterSeconds`` any object of this sweep was given.

    The server's own answer to "how long should I wait", which beats the
    backoff curve when it is offered. The longest rather than the shortest:
    coming back before the API server said to is what it is asking us not
    to do.
    """
    remaining: Counter[str] = field(default_factory=Counter[str])
    """How many objects of each kind this sweep has left to reach."""
    announced: set[str] = field(default_factory=set[str])
    """Kinds ``announce`` has already logged, so each is said once."""

    async def announce(self, kind: str) -> None:
        """Log the first object of *kind* this sweep reaches.

        The only thing a converging run says while it is running, and it
        exists to be aligned against something else. A window of about
        ``concurrency`` adjacent objects is in flight, so this is the front
        of that window rather than a boundary -- near enough to put a
        measurement taken beside the run on the right kind, which is what
        it is for. Reported from nixlab2, where an apiserver gained 982
        MiB in one 15-second sampling window of a 74-second apply and the
        log held nothing to say which objects were in flight at the time.
        """
        async with self.lock:
            if kind in self.announced:
                return
            self.announced.add(kind)
            count = self.remaining[kind]
        _log.info("converging kind", kind=kind, objects=count)


async def converge_queue(  # noqa: PLR0913 -- every argument is an injected seam; see the Protocols above
    specs: Sequence[Manifest],
    *,
    apply: ApplyOne,
    resource_priority: Mapping[str, int] | None = None,
    delete: DeleteOne | None = None,
    should_skip: SkipCheck | None = None,
    gate: GateCheck | None = None,
    dry_run: DryRun | None = None,
    concurrency: int = DEFAULT_CONCURRENCY,
    settle_seconds: float = DEFAULT_SETTLE_SECONDS,
    wait_seconds: float = DEFAULT_WAIT_SECONDS,
    ready_seconds: float = DEFAULT_READY_SECONDS,
    allow_recreate: bool = False,
    clock: Callable[[], float] = anyio.current_time,
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
) -> ConvergeReport:
    """Apply everything, in Helm order, *concurrency* objects at a time.

    One queue rather than a barrier per priority. Objects are sorted by
    *resource_priority* -- Helm's InstallOrder, as ``ekn.resourcePriority``
    gives it -- and workers pull from the front, so the set in flight is a
    window of about *concurrency* adjacent objects in that order.

    That is approximate ordering, not the strict barriers
    :func:`~kappy.apply.apply_and_prune` uses, and the retry is what pays for it. A strict
    barrier guarantees every CustomResourceDefinition is Established before
    any custom resource is attempted. A window does not: at a priority
    boundary a worker can reach a custom resource while its CRD is still
    being served. That arrives as :exc:`~kappy.apply.KindNotServedError`, classifies RETRY, and
    the next sweep gets it. So the ordering is a heuristic that makes retries
    rare, and convergence is what makes them harmless -- which is only true
    because this loop converges. Do not lift this design into a run that
    aborts on first failure.

    Each object is: skip if *should_skip* says so, otherwise apply. The skip
    check is injected because reading live state has two shapes with very
    different costs -- one LIST per kind, or one GET per object -- and that
    choice belongs to the caller that owns the ``Api``, not here.

    *gate* holds an object until what it is ``after`` exists (see
    :data:`AFTER_ANNOTATION`). While objects wait, the run carries on even when
    nothing else progresses, up to *wait_seconds* from the first wait: a
    retried object may be waiting on a waiter, and the settle window alone
    would cut both off.

    *dry_run* makes probes count (see :data:`~kappy.readiness.PROBE_ANNOTATION`); without
    it they are ignored. Each sweep sends only objects that no probed object
    holds (:func:`holder`), so a probed object is a barrier in the queue. Its probe
    runs after each sweep until it passes, for up to *ready_seconds* from
    when the object reached the cluster. Neither the settle window nor
    *wait_seconds* ends the run while a probe runs. A probed object that
    fails fails every object it holds, in the same report: a policy that
    does not act is not fixed by waiting, as a missing ``after`` dependency
    may be.

    *clock* and *sleep* are arguments so a test of the settle timer costs no
    wall time. ``anyio.current_time`` and not ``time.monotonic``: it is the event
    loop's own clock, the one anyio's timeouts measure against, so a
    ``fail_after`` wrapped around this agrees with the settle timer rather than
    drifting from it.
    """
    priorities = resource_priority or {}
    pending = sort_for_apply(specs, priorities)
    workers = max(1, concurrency)
    applied = skipped = 0
    terminal: dict[ObjectKey, Failure] = {}
    last_error: dict[ObjectKey, str] = {}
    diagnoses: dict[ObjectKey, Diagnosis] = {}
    # How many sweeps each object has been through. A report that says an
    # object failed once and a report that says it failed eleven times are
    # different reports, and only the second one says "this is not coming
    # back on its own".
    attempts: Counter[ObjectKey] = Counter()
    probed = probed_objects(pending, priorities) if dry_run is not None else {}
    for item in probed.values():
        if item.effect is Effect.FAILED:
            terminal[item.key] = Failure(item.key, Disposition.TERMINAL, item.verdict)
    pending = [spec for spec in pending if object_key(spec) not in terminal]
    last_progress = clock()
    waiting_since: float | None = None
    attempt = 0

    while pending or _probing(probed):
        sendable: list[Manifest] = []
        held: list[Manifest] = []
        for spec in pending:
            key = object_key(spec)
            by = holder(probed.values(), priority_of(spec, priorities))
            if by is None:
                sendable.append(spec)
            elif by.effect is Effect.FAILED:
                terminal[key] = Failure(key, Disposition.TERMINAL, f"held by {describe(by.key)}, which {by.verdict}")
            else:
                last_error[key] = f"held until {describe(by.key)} is in effect ({by.verdict})"
                held.append(spec)

        for spec in sendable:
            attempts[object_key(spec)] += 1
        state = _Pass(
            lock=anyio.Lock(),
            last_progress=last_progress,
            remaining=Counter(str(spec.get("kind", "?")) for spec in sendable),
        )
        # Buffered to the whole sweep and closed before any worker starts, so
        # a send never blocks and `receive_nowait` ends cleanly on EndOfStream.
        # Nothing is put back during a sweep: a retry goes to the next one,
        # which is what keeps the settle timer meaningful.
        send, receive = anyio.create_memory_object_stream[Manifest](max_buffer_size=max(1, len(sendable)))
        for spec in sendable:
            send.send_nowait(spec)
        send.close()

        async with anyio.create_task_group() as tg:
            for _ in range(min(workers, len(sendable))):
                tg.start_soon(
                    _worker,
                    receive,
                    state,
                    apply,
                    delete,
                    should_skip,
                    gate,
                    allow_recreate,
                    clock,
                )
        receive.close()

        applied += state.applied
        skipped += state.skipped
        terminal.update(state.terminal)
        last_error.update(state.last_error)
        diagnoses.update(state.diagnoses)
        last_progress = state.last_progress
        pending = sort_for_apply([*state.retry, *state.waiting, *held], priorities)

        moved = False
        if dry_run is not None:
            moved, failed = await _advance(
                probed,
                landed=state.landed,
                terminal=state.terminal,
                dry_run=dry_run,
                now=clock,
                ready_seconds=ready_seconds,
            )
            for item in failed:
                terminal[item.key] = Failure(item.key, Disposition.TERMINAL, item.verdict)
            if moved:
                last_progress = clock()

        if not pending and not _probing(probed):
            break
        if moved:
            # Something it held is free, or fails now: no reason to wait.
            continue
        now = clock()
        probing = _probing(probed)
        if state.waiting:
            if waiting_since is None:
                waiting_since = now
            if now - waiting_since >= wait_seconds and not probing:
                _log.warning(
                    "what objects are waiting for never appeared",
                    waiting=len(state.waiting),
                    wait_seconds=wait_seconds,
                )
                break
        elif not probing and settled(last_progress, now, settle_seconds):
            _log.warning(
                "the queue stopped making progress",
                remaining=len(pending),
                settle_seconds=settle_seconds,
            )
            break
        wait = wait_before_retrying(attempt, state.retry_after)
        _log.info("retrying", objects=len(pending), seconds=f"{wait:.1f}", asked_by_server=state.retry_after)
        await sleep(wait)
        attempt += 1

    stuck = [
        Failure(
            object_key(spec),
            Disposition.RETRY,
            last_error.get(object_key(spec), ""),
            diagnosis=diagnoses.get(object_key(spec)),
            attempts=attempts[object_key(spec)],
        )
        for spec in pending
    ]
    terminal = {key: replace(failure, attempts=attempts[key]) for key, failure in terminal.items()}
    return ConvergeReport(
        applied=applied,
        skipped=skipped,
        failures=[*terminal.values(), *stuck],
    )


def _probing(probed: Mapping[ObjectKey, Probed]) -> bool:
    return any(item.effect is Effect.PROBING for item in probed.values())


async def _advance(  # noqa: PLR0913 -- one caller, and every argument is state that caller holds
    probed: Mapping[ObjectKey, Probed],
    *,
    landed: Iterable[ObjectKey],
    terminal: Mapping[ObjectKey, Failure],
    dry_run: DryRun,
    now: Callable[[], float],
    ready_seconds: float,
) -> tuple[bool, list[Probed]]:
    """Move probed objects on after a sweep, and probe each one on the cluster.

    Returns whether any came into effect or failed, and those that failed by
    their probe: they applied, so no other failure names them.

    A probed object in ``retry`` stays UNSENT and is not probed: it is not on
    the cluster yet. One that failed to apply fails the objects it holds.
    """
    before = {key: item.effect for key, item in probed.items()}
    for key in landed:
        item = probed.get(key)
        if item is not None and item.effect is Effect.UNSENT:
            item.effect = Effect.PROBING
            item.since = now()
    for key, failure in terminal.items():
        item = probed.get(key)
        if item is not None and item.effect is Effect.UNSENT:
            item.fail(f"did not apply: {failure.error}")
    for item in probed.values():
        if item.effect is Effect.PROBING:
            await _confirm(item, dry_run, now=now, ready_seconds=ready_seconds)
    resolved = [
        item
        for key, item in probed.items()
        if item.effect is not before[key] and item.effect in {Effect.EFFECTIVE, Effect.FAILED}
    ]
    failed = [item for item in resolved if item.effect is Effect.FAILED and item.key not in terminal]
    return bool(resolved), failed


async def _worker(  # noqa: PLR0913 -- the shared state of one sweep, passed rather than closed over
    receive: MemoryObjectReceiveStream[Manifest],
    state: _Pass,
    apply: ApplyOne,
    delete: DeleteOne | None,
    should_skip: SkipCheck | None,
    gate: GateCheck | None,
    allow_recreate: bool,
    clock: Callable[[], float],
) -> None:
    """Pull objects off the queue until it is empty, applying each."""
    while True:
        try:
            spec = receive.receive_nowait()
        except (anyio.EndOfStream, anyio.WouldBlock):
            return
        await state.announce(str(spec.get("kind", "?")))
        await _process(
            spec,
            state=state,
            apply=apply,
            delete=delete,
            should_skip=should_skip,
            gate=gate,
            allow_recreate=allow_recreate,
            clock=clock,
        )


async def _skips(should_skip: SkipCheck, spec: Manifest, key: ObjectKey) -> bool:
    """*should_skip*, with an error read as "not skipped".

    The apply that follows meets the same error, where :func:`classify` decides
    and the report names it. Raised here, it ended the whole run with no
    report (nixidae/nixidae#1448).
    """
    try:
        return await should_skip(spec)
    except Exception as exc:  # noqa: BLE001 -- the apply step classifies it
        _log.debug("skip check failed", namespace=key[0], kind=key[1], name=key[2], error=str(exc))
        return False


async def _process(  # noqa: PLR0913 -- the shared state of one sweep, passed rather than closed over
    spec: Manifest,
    *,
    state: _Pass,
    apply: ApplyOne,
    delete: DeleteOne | None,
    should_skip: SkipCheck | None,
    gate: GateCheck | None,
    allow_recreate: bool,
    clock: Callable[[], float],
) -> None:
    """One object: leave it alone if it is unchanged, hold it if what it is
    ``after`` is missing, otherwise apply it."""
    key = object_key(spec)

    if should_skip is not None and await _skips(should_skip, spec, key):
        async with state.lock:
            state.skipped += 1
            state.landed.add(key)
        _log.debug("unchanged", namespace=key[0], kind=key[1], name=key[2])
        return

    if gate is not None:
        try:
            missing = await gate(spec)
        except ValueError as exc:
            # An `after` annotation that does not parse is the render's
            # fault, and waiting would not change it.
            async with state.lock:
                state.last_error[key] = f"{AFTER_ANNOTATION}: {exc}"
                state.terminal[key] = Failure(key, Disposition.TERMINAL, state.last_error[key])
            return
        if missing:
            async with state.lock:
                state.last_error[key] = f"waiting for {', '.join(missing)}"
                state.waiting.append(spec)
            _log.debug("waiting", namespace=key[0], kind=key[1], name=key[2], missing=list(missing))
            return

    try:
        applied = await apply(spec)
    except Exception as exc:
        # Broad on purpose: `classify` is the whole policy, and it answers
        # TERMINAL for anything it does not know.
        disposition = classify(exc)
        found = diagnose(exc)
        async with state.lock:
            state.last_error[key] = found.summary()
            state.diagnoses[key] = found
            if found.retry_after is not None:
                state.retry_after = max(state.retry_after or 0.0, found.retry_after)
        if disposition is Disposition.RECREATE:
            disposition = await _recreate(
                spec,
                key=key,
                apply=apply,
                delete=delete,
                allow_recreate=allow_recreate,
                last_error=state.last_error,
            )
        async with state.lock:
            if disposition is Disposition.TERMINAL:
                state.terminal[key] = Failure(
                    key,
                    Disposition.TERMINAL,
                    state.last_error[key],
                    diagnosis=state.diagnoses.get(key),
                )
                return
            if disposition is Disposition.RETRY:
                state.retry.append(spec)
                return
            state.applied += 1
            state.landed.add(key)
            state.last_progress = clock()
        _log.debug("recreated", namespace=key[0], kind=key[1], name=key[2])
    else:
        terminating = _applied_but_terminating(applied)
        if terminating is not None:
            async with state.lock:
                state.last_error[key] = terminating.summary()
                state.diagnoses[key] = terminating
                state.retry.append(spec)
            # `last_progress` deliberately untouched. Nothing converged, and
            # the settle timer has to measure that rather than be reset by an
            # apply the cluster is about to undo.
            _log.debug("applied into a deleting object", namespace=key[0], kind=key[1], name=key[2])
            return
        async with state.lock:
            state.applied += 1
            state.landed.add(key)
            state.last_progress = clock()
        _log.debug("applied", namespace=key[0], kind=key[1], name=key[2])


async def converge_barrier(  # noqa: PLR0913 -- every argument is an injected seam; see the Protocols above
    specs: Sequence[Manifest],
    *,
    apply: ApplyOne,
    delete: DeleteOne | None = None,
    should_skip: SkipCheck | None = None,
    gate: GateCheck | None = None,
    settle_seconds: float = DEFAULT_SETTLE_SECONDS,
    wait_seconds: float = DEFAULT_WAIT_SECONDS,
    allow_recreate: bool = False,
    clock: Callable[[], float] = anyio.current_time,
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
) -> list[Failure]:
    """:func:`converge_queue` over one priority group, one object at a time.

    The objects that never applied, with the last error each gave. An empty
    list means the group is clean.
    """
    report = await converge_queue(
        specs,
        apply=apply,
        delete=delete,
        should_skip=should_skip,
        gate=gate,
        concurrency=1,
        settle_seconds=settle_seconds,
        wait_seconds=wait_seconds,
        allow_recreate=allow_recreate,
        clock=clock,
        sleep=sleep,
    )
    return report.failures


async def converge_objects(  # noqa: PLR0913 -- every argument is an injected seam; see the Protocols above
    tiers: Sequence[Sequence[Manifest]],
    *,
    apply: ApplyOne,
    delete: DeleteOne | None = None,
    after_barrier: Callable[[Sequence[APIObject]], Awaitable[None]] | None = None,
    dry_run: DryRun | None = None,
    settle_seconds: float = DEFAULT_SETTLE_SECONDS,
    ready_seconds: float = DEFAULT_READY_SECONDS,
    allow_recreate: bool = False,
    keep_going: bool = False,
    clock: Callable[[], float] = anyio.current_time,
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
) -> list[Failure]:
    """Converge every barrier in order, and report what never applied.

    *after_barrier* receives the objects that barrier applied, so a caller
    can wait for the CRDs among them to become Established. This module
    knows nothing about kr8s, and that hook is why it does not have to: the
    wait needs an ``APIObject`` and the policy here needs none.

    With *dry_run*, a barrier ends only when each of its objects that
    carries a probe is in effect (:func:`~kappy.readiness.wait_effective`); one that is
    not by *ready_seconds* fails the barrier.

    Without *keep_going*, a barrier that stops making progress ends the run.
    The barriers are an ordering, so carrying on past an unfinished one
    applies objects whose prerequisites are known to be missing -- which
    produces a second wave of failures that say nothing about the first.
    """
    failures: list[Failure] = []
    for index, tier in enumerate(tiers, start=1):
        _log.info("converging", barrier=f"{index}/{len(tiers)}", objects=len(tier))
        applied: list[APIObject] = []

        async def record(spec: Manifest, _applied: list[APIObject] = applied) -> APIObject:
            obj = await apply(spec)
            _applied.append(obj)
            return obj

        tier_failures = await converge_barrier(
            tier,
            apply=record,
            delete=delete,
            settle_seconds=settle_seconds,
            allow_recreate=allow_recreate,
            clock=clock,
            sleep=sleep,
        )
        if after_barrier is not None:
            await after_barrier(applied)
        if dry_run is not None:
            failed_keys = {failure.key for failure in tier_failures}
            tier_failures.extend(
                await _wait_tier_effective(
                    [spec for spec in tier if object_key(spec) not in failed_keys],
                    dry_run,
                    ready_seconds=ready_seconds,
                    clock=clock,
                    sleep=sleep,
                ),
            )
        failures.extend(tier_failures)
        if tier_failures and not keep_going:
            _log.error(
                "barrier did not finish; stopping",
                barrier=f"{index}/{len(tiers)}",
                failed=len(tier_failures),
                remaining_barriers=len(tiers) - index,
            )
            break
    return failures


async def _wait_tier_effective(
    tier: Sequence[Manifest],
    dry_run: DryRun,
    *,
    ready_seconds: float,
    clock: Callable[[], float],
    sleep: Callable[[float], Awaitable[None]],
) -> list[Failure]:
    """Wait for each probed object of an applied barrier to be in effect."""
    failures: list[Failure] = []
    for spec in tier:
        try:
            await wait_object_effective(spec, dry_run, seconds=ready_seconds, clock=clock, sleep=sleep)
        except (ValueError, NotEffectiveError, UnusableProbeError) as exc:
            failures.append(Failure(object_key(spec), Disposition.TERMINAL, str(exc)))
    return failures


async def _recreate(  # noqa: PLR0913 -- one caller, and every argument is state that caller holds
    spec: Manifest,
    *,
    key: ObjectKey,
    apply: ApplyOne,
    delete: DeleteOne | None,
    allow_recreate: bool,
    last_error: dict[ObjectKey, str],
) -> Disposition:
    """Delete an object with an immutable field, then apply it again.

    Refusing is the default. A recreate is a delete, and a delete of the
    wrong object is the one failure in this module that no later run can
    undo -- so it happens only when the operator or the object's author
    asked for it (:data:`RECREATE_ANNOTATION`), only for a kind that
    :data:`RECREATE_DENY_KINDS` allows, and only when the object does not carry
    the opt-out annotation.
    """
    if not (allow_recreate or _opts_in(spec)) or delete is None:
        last_error[key] = (
            f"{last_error[key]} (immutable; pass --allow-recreate, or set {RECREATE_ANNOTATION}: "
            '"true" on the object, to delete and re-apply)'
        )
        return Disposition.TERMINAL
    if not may_recreate(spec):
        last_error[key] = f"{last_error[key]} ({_why_not_recreated(spec)})"
        return Disposition.TERMINAL
    try:
        await delete(spec)
    except Exception as exc:
        last_error[key] = f"{exc} (deleting it for a recreate)"
        return Disposition.TERMINAL
    try:
        await apply(spec)
    except Exception as exc:
        # A recreate that fails is reported, never retried: the delete has
        # already happened, so a second round would apply into a gap nobody
        # asked for.
        last_error[key] = _recreate_error(exc)
        return Disposition.TERMINAL
    return Disposition.RECREATE


def _recreate_error(exc: BaseException) -> str:
    """The message for an apply that failed after its delete succeeded.

    ``409 AlreadyExists`` here is the one failure that names its own cause: the
    delete returned before the object was gone, which :class:`DeleteOne` says it
    must not. Left unnamed it reads as an ordinary conflict, retries, and
    reports a slow barrier rather than a broken delete.
    """
    if isinstance(exc, kr8s.ServerError) and _status_code(exc) == HTTPStatus.CONFLICT:
        return (
            f"{exc} (re-applying after a recreate. The delete returned before the object was gone, "
            f"so the create raced it -- see DeleteOne, which must poll until the object is absent.)"
        )
    return f"{exc} (re-applying after a recreate)"


__all__ = [
    "AFTER_ANNOTATION",
    "DEFAULT_SETTLE_SECONDS",
    "DEFAULT_WAIT_SECONDS",
    "RECREATE_ANNOTATION",
    "RECREATE_DENY_KINDS",
    "RECREATE_OPT_OUT_ANNOTATION",
    "AfterRef",
    "Disposition",
    "Effect",
    "Failure",
    "GateCheck",
    "Probed",
    "after_refs",
    "classify",
    "converge_barrier",
    "converge_objects",
    "describe",
    "holder",
    "may_recreate",
    "object_key",
    "priority_of",
    "probed_objects",
    "settled",
]
