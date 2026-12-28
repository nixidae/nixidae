from __future__ import annotations

import random
from typing import TYPE_CHECKING, Final, NamedTuple, Protocol, TypedDict, cast

import anyio
import kr8s
import structlog
from kr8s.asyncio.objects import APIObject, get_class, new_class

from .readiness import PROBE_ANNOTATION, UnusableProbeError, probe_of, wait_effective

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence

    from kr8s.asyncio import Api  # kr8s.asyncio.api() returns this, not kr8s.Api

    from .readiness import DryRun

type JsonValue = bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None

_log = structlog.get_logger()

# Where a kind with no configured priority sorts -- in practice, every custom
# resource, since `ekn.resourcePriority` lists only built-in kinds.
#
# Deliberately a round number in the middle of nothing, rather than "last".
# Helm's rule for kinds outside its InstallOrder is "unknown kind is last"
# (the literal comment in pkg/release/v1/util/kind_sorter.go) and that rule is
# wrong: the last entries of that order are the admission webhook
# configurations, so sorting unknowns after it applies every custom resource
# *behind* the webhooks that intercept it. During a bootstrap the webhook's
# backing workload was applied seconds earlier and is not serving yet, so each
# intercepted write blocks for the webhook's full `timeoutSeconds`. On
# kube-prometheus-stack that is two 10s webhooks over 19 PrometheusRules:
# roughly six minutes of an apply doing nothing.
#
# So this sits above Helm's whole range (numbered in tens, topping out at 380)
# but below anything `ekn.resourcePriority` numbers past it. That leaves
# 381..999 for "late, but before custom resources" and 1001+ for "after custom
# resources", which is where easykubenix/ekn.nix puts APIService and the two
# webhook configurations.
#
# tests/test_eval.py asserts that relationship against the real evaluated
# option -- it is the only thing tying these numbers to that file, and it
# spans two languages, so renumbering either side fails loudly rather than
# silently reintroducing the stall.
DEFAULT_BARRIER_PRIORITY = 1000

# `delivery_managers` is the set of field managers whose objects a prune may
# delete.
#
# **Deliberately not an engine-manager set, and the difference is the whole
# point.** That set decides what is *not* worth reporting as a foreign owner,
# and `kube-controller-manager` belongs in it because it owns a field on
# nearly everything. It must never gate a delete: the endpoints controller
# *is* `kube-controller-manager`, so a prune that trusted that set would
# delete every Endpoints object it could see.
#
# Measured on nixlab2 (2026-09-17), read-only. Of 111 objects inside the
# selector this module builds, **14 would have been deleted by a prune that
# checked labels alone**, and none had ever been touched by the caller or by
# the GitOps engine. They are controller-generated children that *inherit
# their parent's labels*: the endpoints controller copies a Service's
# `metadata.labels` onto its Endpoints and EndpointSlice, and cert-manager
# copies a Certificate's onto its CertificateRequest.
#
# Six of those fourteen carry no `ownerReferences` at all -- the legacy
# endpoints controller sets none -- and one of the six is
# `kube-system/coredns`. So this check is the load-bearing one and `_owner`
# cannot stand in for it.
#
# The number grows with what this mode does. Only 6 Services carried the
# environment label then, because only a bootstrap unit had been applied by
# the caller; a full apply stamps it on all 57, and every child inherits it.

type Manifest = dict[str, JsonValue]


CLUSTER_SCOPED: Final = "none"
"""The namespace an :class:`ObjectKey` names for a cluster-scoped object."""


class ObjectKey(NamedTuple):
    """Which object a manifest or a live object is."""

    namespace: str
    kind: str
    name: str


def object_key(spec: Manifest) -> ObjectKey:
    """The ``(namespace, kind, name)`` identity of a rendered manifest."""
    metadata_value = spec.get("metadata") or {}
    metadata = metadata_value if isinstance(metadata_value, dict) else {}
    namespace = metadata.get("namespace")
    name = metadata.get("name")
    kind = spec.get("kind")
    return ObjectKey(
        str(namespace) if isinstance(namespace, str) else CLUSTER_SCOPED,
        str(kind) if isinstance(kind, str) else "?",
        str(name) if isinstance(name, str) else "?",
    )


def describe(key: ObjectKey) -> str:
    """``Kind/namespace/name``, or ``Kind/name`` for a cluster-scoped object."""
    if key.namespace == CLUSTER_SCOPED:
        return f"{key.kind}/{key.name}"
    return f"{key.kind}/{key.namespace}/{key.name}"


def raw_manifest(obj: APIObject) -> Manifest:
    """``obj.raw``, typed. kr8s leaves ``raw`` untyped; ``{}`` when it holds no object."""
    raw = cast("JsonValue", obj.raw)
    return raw if isinstance(raw, dict) else {}


def raw_metadata(obj: APIObject) -> Manifest:
    """``obj.raw["metadata"]``, typed; ``{}`` when it holds none."""
    metadata = raw_manifest(obj).get("metadata")
    return metadata if isinstance(metadata, dict) else {}


class ApplyCache(Protocol):
    """A caller's record of what was last applied, which lets an apply skip an object.

    ``ekn.fastcache`` is the implementation ``ekn kubeapply`` passes.
    """

    assume_unchanged: bool

    def may_skip(self, spec: Manifest, *, field_manager: str) -> bool: ...

    def unchanged(self, spec: Manifest, *, field_manager: str, key: ObjectKey) -> bool: ...

    def record(self, spec: Manifest, *, field_manager: str, resource_version: str | None) -> None: ...


def barriers(
    objects: list[Manifest],
    resource_priority: dict[str, int],
) -> list[list[Manifest]]:
    """Group objects into ordered apply barriers by kind priority.

    *resource_priority* is ``ekn.resourcePriority`` (Helm's InstallOrder by
    default): objects whose kind has a lower number land in an earlier
    barrier -- fully applied, and for CRDs waited on to become Established,
    before the next barrier starts.

    Kinds with no configured priority share a barrier at
    :data:`DEFAULT_BARRIER_PRIORITY`, which is *not* last: kinds numbered above it
    apply afterwards. See that constant for why.
    """
    grouped: dict[int, list[Manifest]] = {}
    for obj in objects:
        kind = obj.get("kind", "")
        kind_str = kind if isinstance(kind, str) else ""
        priority = resource_priority.get(kind_str, DEFAULT_BARRIER_PRIORITY)
        grouped.setdefault(priority, []).append(obj)
    return [grouped[priority] for priority in sorted(grouped)]


class KindNotServedError(ValueError):
    """The API server serves no such kind, so nothing can be applied to it.

    Raised by :func:`discover`, which never reaches a PATCH: discovery answers
    200 and simply lacks the kind. A converging apply has to tell this from
    a real failure, because it is the ordinary state of a custom kind whose
    CustomResourceDefinition is in a later part of the same run.

    A ``ValueError`` and not a ``LookupError``. ``clusterdiff`` already
    catches ``ValueError`` from :func:`build_object` for precisely this case, and
    reports it per object rather than aborting the diff. A new base class
    would silently stop that working.
    """


class GroupKind(NamedTuple):
    """Which kind of which API group. Two groups may serve kinds of one name."""

    group: str
    kind: str


def _group_kind(cls: type[APIObject]) -> GroupKind:
    return GroupKind(cls.version.rpartition("/")[0], cls.kind)


class Resource(TypedDict):
    """One entry of the API server's discovery document, as :func:`discover` reads it."""

    version: str
    kind: str
    name: str
    singularName: str
    namespaced: bool


async def _discovery(api: Api, *, uncached: bool) -> list[Resource]:
    # kr8s's discovery methods have no upstream return annotation, so the cast is
    # the boundary: everything past it is typed.
    fetch = cast(
        "Awaitable[list[Resource]]",
        api.async_api_resources_uncached() if uncached else api.async_api_resources(),
    )
    return await fetch


async def discover(api: Api, kind: str, api_version: str) -> tuple[str, bool]:
    """The plural name and the namespaced-ness of one kind, from the API
    server's own discovery document.

    Not ``api.async_lookup_kind``. A manifest carries *kind* and
    ``apiVersion``, which identify a resource exactly, so this matches on those
    two and changes neither one's case. ``async_lookup_kind`` takes a single
    ``"Kind.group"`` string, lowercases it, and then tries each resource's
    plural, Kind, singular and short names in turn -- a fuzzier question than
    the caller is asking, and it answers ``ValueError: Kind ... not found``
    where a failure here can say which kind in which version and what to do
    about it.

    This used to exist because that lookup was also *wrong*: it compared a
    lowercased name against the CamelCase *kind*, so a CRD whose singular is
    not the lowercased Kind matched none of the four.
    ``NetworkAttachmentDefinition`` is none of
    ``network-attachment-definitions``, ``network-attachment-definition`` or
    ``networkattachmentdefinition``, so an apply died seconds after waiting for
    that very CRD to become Established. Fixed in the umbrella's kr8s fork,
    which folds case there; see issue #29.

    The second read is the other half. kr8s caches discovery for six hours,
    because kubectl does, and a CRD an earlier barrier of this same apply
    created is not in a cache filled before it existed. The uncached read only
    happens when the cached answer misses, so an apply that introduces no new
    kind still costs one discovery.
    """
    for uncached in (False, True):
        resources = await _discovery(api, uncached=uncached)
        for resource in resources:
            if resource.get("kind") == kind and resource.get("version") == api_version:
                return resource["name"], resource["namespaced"]
    msg = (
        f"the API server serves no {kind} in {api_version}. "
        "A CustomResourceDefinition that establishes it has to be applied first."
    )
    raise KindNotServedError(msg)


async def build_object(spec: Manifest, api: Api) -> APIObject:
    """Turn a raw manifest dict into a kr8s APIObject, resolving plural/
    namespaced-ness for kinds kr8s doesn't have a builtin class for (i.e.
    almost every CRD) against the live API server's own discovery info,
    rather than guessing a plural by string mangling.
    """
    kind = spec["kind"]
    if not isinstance(kind, str):
        raise TypeError(f"manifest 'kind' must be a string, got {type(kind).__name__}")
    api_version = spec.get("apiVersion", "v1")
    if not isinstance(api_version, str):
        raise TypeError(f"manifest 'apiVersion' must be a string, got {type(api_version).__name__}")
    try:
        cls = get_class(kind, api_version)
    except KeyError:
        plural, namespaced = await discover(api, kind, api_version)
        cls = new_class(kind, api_version, namespaced=namespaced, plural=plural)
    return cls(spec, api=api)


async def ssa_apply(
    obj: APIObject,
    *,
    field_manager: str,
    force: bool = True,
    dry_run: bool = False,
) -> Manifest:
    """Server-side apply.

    ``dry_run=True`` (used by ``ekn clusterdiff``) asks the API server to
    compute and return the would-be-merged object without persisting
    anything -- ``obj.raw`` is left untouched in that case, since it isn't a
    real apply.

    This used to build the PATCH by hand out of ``call_api``, because kr8s's
    ``.patch()`` covers merge-patch and json-patch only and had no form for
    server-side apply at all. ``APIObject.async_apply`` is that form, carried
    in the umbrella's kr8s fork for upstreaming. See issue #29.

    That form is now kr8s-org/kr8s#721, rebased in the fork, so the arguments
    are its names: ``server_side=True`` because it also does client-side
    strategic merge and defaults to that, and ``force_conflicts`` rather than
    *force*. ``validate="warn"`` keeps the API server's own default, which is
    what the hand-built PATCH got; the upstream default is ``"strict"`` and
    would start rejecting manifests that deploy today.
    """
    result = cast(
        "JsonValue",
        await obj.async_apply(
            server_side=True,
            field_manager=field_manager,
            force_conflicts=force,
            dry_run=dry_run,
            validate="warn",
        ),
    )
    if not isinstance(result, dict):
        raise TypeError(f"server-side apply response must be an object, got {type(result).__name__}")
    return result


async def apply_one(spec: Manifest, api: Api, *, field_manager: str) -> APIObject:
    """Build and server-side-apply a single manifest, returning the resulting
    APIObject.

    The shared "put this object on the cluster" primitive: :func:`apply_and_prune`'s
    tier loop calls this per environment-labeled object it tracks for
    pruning, and ``ekn.sops.ensure_age_identities``' cluster-bootstrap step
    calls it directly for its Namespace/Secret objects -- which deliberately
    skip environment labeling (they aren't part of any :func:`apply_and_prune`
    generation and must never be pruned), so that decision stays with each
    caller rather than being baked in here.
    """
    obj = await build_object(spec, api)
    await ssa_apply(obj, field_manager=field_manager)
    return obj


def dry_runner(api: Api, *, field_manager: str) -> DryRun:
    """:class:`~kappy.readiness.DryRun` against *api*: a server-side apply with ``dryRun=All``.

    Through :func:`ssa_apply` and not through an apply step that records: a probe
    belongs in no prune scope and no apply cache.
    """

    async def dry_run(request: Manifest) -> Manifest:
        obj = await build_object(request, api)
        if await obj.async_exists():
            # The dry-run would be an UPDATE, and a CREATE-only policy lets
            # an UPDATE through untouched: the probe would wait for nothing.
            msg = (
                f"{obj.kind} {obj.namespace or ''}/{obj.name} exists, so a dry-run of it is an UPDATE. "
                "Give the probe a name that nothing creates."
            )
            raise UnusableProbeError(msg)
        return await ssa_apply(obj, field_manager=field_manager, dry_run=True)

    return dry_run


async def wait_object_effective(
    spec: Manifest,
    dry_run: DryRun,
    *,
    seconds: float,
    clock: Callable[[], float] = anyio.current_time,
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
) -> None:
    """Wait until *spec* is in effect, when it carries a probe.

    For a barrier: everything after it waits for this. Raises ``ValueError``
    for a malformed probe, :exc:`~kappy.readiness.UnusableProbeError` and :exc:`~kappy.readiness.NotEffectiveError`
    otherwise; each message names the object.
    """
    what = describe(object_key(spec))
    try:
        probe = probe_of(spec)
    except ValueError as exc:
        msg = f"{what} has a malformed {PROBE_ANNOTATION}: {exc}"
        raise ValueError(msg) from exc
    if probe is None:
        return
    _log.info("waiting for it to come into effect", object=what, timeout=seconds)
    try:
        await wait_effective(probe, dry_run, what=what, seconds=seconds, clock=clock, sleep=sleep)
    except UnusableProbeError as exc:
        msg = f"{what} has a probe that cannot answer: {exc}"
        raise UnusableProbeError(msg) from exc


def api_object_key(obj: APIObject) -> ObjectKey:
    return ObjectKey(obj.namespace or CLUSTER_SCOPED, obj.kind, obj.name)


def resource_version(obj: APIObject) -> str | None:
    """Where the API server says this object landed, after an apply.

    ``async_apply`` replaces ``obj.raw`` with the merged object the server
    returned, so this is the live version and not the one the manifest
    carried -- a rendered manifest carries none at all.

    ``None`` for a response that named no version. ``fastcache`` records it as an
    entry it will never skip on, which is the only safe reading of "this run
    does not know where the object is".
    """
    version = raw_metadata(obj).get("resourceVersion")
    return version if isinstance(version, str) else None


def field_manager_for(
    spec: Manifest,
    *,
    default: str,
    unit_managers: Mapping[str, str] | None,
    unit_label: str,
) -> str:
    """Which manager to apply one object as.

    *unit_managers* maps unit name to its ``fieldManager``. ``None`` means "use
    *default* for everything", which is what a whole-instance apply did
    before this existed and what it still does unless the engine is paused.

    **Why per object.** A whole-instance apply is one group, so it applied
    everything as ``ekn`` even though every object carries the unit that
    declares a manager. That is right for an apply that runs again -- it
    keeps conflict detection -- and wrong for a full deploy standing in for
    a paused engine, which has a successor and does not run again. Server-
    side apply only drops a field when its *owning* manager stops declaring
    it, so a field written as ``ekn`` and later removed from the configuration
    is not removed by the engine re-applying as its own manager: ``force``
    takes contested fields, it does not drop fields another manager owns.
    Orphaned, silently, for ever.

    **Only safe while that engine is stopped.** Two writers sharing one
    manager name are one manager to the API server, so each apply's field
    set replaces the other's -- ``ekn`` applying the working copy and the
    engine applying committed git would each remove what the other declared.
    That is active flapping and waiting does not fix it. Hence the caller
    passes ``None`` unless the pause is in effect.
    """
    if not unit_managers:
        return default
    metadata = spec.get("metadata")
    labels = metadata.get("labels") if isinstance(metadata, dict) else None
    unit = labels.get(unit_label) if isinstance(labels, dict) else None
    if not isinstance(unit, str):
        return default
    return unit_managers.get(unit, default)


def with_environment_label(spec: Manifest, label: str, value: str) -> Manifest:
    """Stamp ``ekn.dev/environment`` onto a copy of *spec*.

    Public because both applies need it and both must stamp identically: a
    converging run and a barrier run have to leave the same prune scope, and
    an object stamped by only one of them is one the other would delete.
    """
    labeled = dict(spec)
    metadata_value = labeled.get("metadata") or {}
    metadata: Manifest = dict(metadata_value) if isinstance(metadata_value, dict) else {}
    labels_value = metadata.get("labels") or {}
    labels: dict[str, JsonValue] = dict(labels_value) if isinstance(labels_value, dict) else {}
    labels[label] = value
    metadata["labels"] = labels
    labeled["metadata"] = metadata
    return labeled


async def _wait_established(crd: APIObject, seconds: float) -> None:
    """Wait for one CRD to report Established, and name it if it never does.

    ``anyio.fail_after``, and not a ``timeout=`` argument. The context
    manager keeps a float away from ``kr8s``' ``wait``, which annotates its own
    ``timeout`` as ``int | None`` although the ``async_wait`` under it takes
    ``int | float | None``.

    A cancel scope expires only when the cancellation it delivered comes back
    out of the scope, where ``asyncio.timeout`` keys on the deadline alone. So
    this is right exactly while ``kr8s.wait`` passes a cancellation on, which is
    what the test for a CRD that never establishes states.

    *seconds*, and not *timeout*: the value is the argument of the context
    manager below, not a deadline this function passes on to something else.
    ``ASYNC109`` reads the name, and the name it warns about means the second
    thing.

    This used to retry around a ``kr8s`` race as well: a CRD the API server
    had accepted but not yet given conditions made ``wait`` raise
    ``TypeError: 'NoneType' object is not iterable``. The fork fixes that in
    ``kr8s``, so an empty status now reads as a condition not met.
    """
    try:
        with anyio.fail_after(seconds):
            await crd.wait("condition=Established")
    except TimeoutError as exc:
        msg = f"CRD {crd.name} did not become Established within {seconds}s"
        raise TimeoutError(msg) from exc


async def apply_and_prune(  # noqa: PLR0913 -- tracked complexity/arg-count debt, nixidae/nixidae#2027
    objects: list[Manifest],
    *,
    api: Api,
    environment: str,
    unit: str | None = None,
    environment_label: str,
    unit_label: str,
    resource_priority: dict[str, int] | None = None,
    field_manager: str,
    delivery_managers: Collection[str] = (),
    crd_establish_timeout: int = 60,
    ready_seconds: float | None = None,
    prune: bool = True,
    prune_kinds: Mapping[str, str] | None = None,
    hand_applied: Collection[str] = (),
    declared_units: Collection[str] | None = None,
    protect: set[ObjectKey] | None = None,
    cache: ApplyCache | None = None,
) -> None:
    """Apply *objects* in barrier order, then (if *prune*) prune anything
    previously applied in the same scope that this run no longer generates.

    *environment* is stamped onto every applied object as *environment_label*.
    *unit* names the deployment unit this apply covers, or ``None`` for a
    whole-instance apply; it is never stamped, because easykubenix renders
    *unit_label* into the manifests themselves. Together they pick the prune
    scope -- see :func:`prune_selector`.

    *hand_applied* names the units a whole-instance prune must not touch, and
    is ignored when *unit* is set. See :func:`prune_selector`. *declared_units* is
    every unit the configuration declares, read only to warn -- see ``_delete``.
    ``None`` means the caller has no registry to check against, so it says
    nothing rather than warning about every labelled object it prunes.

    *prune_kinds* maps kind to apiVersion, and each entry is scanned for
    pruning whether or not this apply touched that kind. ``ekn kubeapply``
    passes ``kubernetes.apiMappings``. Without it, pruning only scans kinds
    present in *this* apply, in every API group that serves them, so removing the last object of some kind from
    the configuration leaves every stale object of that kind behind -- which
    is exactly the case a whole-instance ``--prune`` exists to answer.

    A kind the cluster does not serve is skipped, not an error: a mapping is
    what the configuration knows, not what this cluster has. It carries the
    apiVersion rather than the bare kind because the scan needs a *class*,
    and resolving a bare name goes through the ``async_lookup_kind`` path
    :func:`discover` exists to avoid.

    Residual gap, and it needs API discovery to close: ``apiMappings`` is
    evaluated from the current configuration, and a removed Helm chart takes
    the mappings its CRDs taught with it (see ``lib/importYaml.nix``). Built-in
    kinds are covered; the custom kinds of a wholly removed component are
    not.

    *protect* names ``(namespace, kind, name)`` identities that pruning must
    never delete, even though this apply did not produce them. Absence from
    the desired set normally means "removed from the configuration"; for
    these it means "this run could not safely produce it", which is not the
    same thing and must not be answered with a delete.

    The case it exists for is a seeded credential. ``seeds.resolve`` leaves an
    object out of the apply set when the live value cannot be read back --
    a non-UTF-8 value, or the key already gone -- because there is nothing to
    write back and applying the rendered object would overwrite the
    credential with the literal ``$ekn:env:VARNAME``. Without this, the very
    next ``--prune`` deletes a credential nobody can recreate: the variable was
    exported once, at bootstrap, and is long gone from the environment.

    *cache* is ``ekn.fastcache``'s local record of what was last applied. It
    decides two things per object: whether to send it at all, and whether to
    remember it once sent. An object it answers for is still built and still
    enters the desired set -- absence from that set is answered with a delete,
    and "already correct" is not "removed from the configuration".

    *ready_seconds* makes a barrier end only when each of its objects that
    carries :data:`~kappy.readiness.PROBE_ANNOTATION` is in effect, for up to that long
    each. None ignores probes: a validation apiserver runs no webhook
    backends, so a probe there waits for something that never comes.

    ``prune=False`` (the default for ``ekn kubeapply`` against a real cluster,
    e.g. a narrow ``--target`` slice) avoids pruning objects that are simply
    outside the current apply's scope -- the same "two controllers fighting
    over pruning" concern easykubenix's ``kluctl.excludeDeploymentUnits``
    documents.
    """
    resource_priority = resource_priority or {}
    protected = protect or set()
    if unit is not None:
        _check_unit_labels(objects, unit, unit_label)
    # Every object this apply produced, keyed as the prune scan keys them, and
    # carrying the class it was applied through. See `prune_generation`.
    desired: dict[ObjectKey, type[APIObject]] = {}

    # Progress is logged at INFO per barrier, not per object. An apply of a few
    # hundred objects otherwise runs completely silently for minutes -- every
    # CRD in it can hold a barrier open for up to `crd_establish_timeout`, and
    # a caller with no output cannot tell that from a hang. Per-object stays at
    # DEBUG; the barrier is the unit where the waiting actually happens.
    tiers = barriers(objects, resource_priority)
    for index, tier in enumerate(tiers, start=1):
        _log.info("applying", barrier=f"{index}/{len(tiers)}", objects=len(tier))
        applied: list[APIObject] = []
        unestablished: list[tuple[Manifest, str | None]] = []
        for spec in tier:
            labeled = with_environment_label(spec, environment_label, environment)
            # Built before the cache is asked, because the cache's question is
            # about the object's live identity and only the built object knows
            # it -- a manifest naming no namespace resolves to the API's
            # default one here. Both branches built it anyway.
            obj = await build_object(labeled, api)
            key = api_object_key(obj)
            if cache is not None and cache.unchanged(spec, field_manager=field_manager, key=key):
                # Kept out of `applied`: a CustomResourceDefinition is recorded
                # only once it is Established (below), so a cached one is.
                desired[key] = type(obj)
                _log.debug("unchanged", kind=obj.kind, namespace=obj.namespace, name=obj.name)
                continue
            await ssa_apply(obj, field_manager=field_manager)
            applied.append(obj)
            desired[key] = type(obj)
            if obj.kind == "CustomResourceDefinition":
                # A run that dies before the wait must not leave it skippable
                # (nixidae/nixidae#1447).
                unestablished.append((spec, resource_version(obj)))
            elif cache is not None:
                cache.record(spec, field_manager=field_manager, resource_version=resource_version(obj))
            _log.debug("applied", kind=obj.kind, namespace=obj.namespace, name=obj.name)

        crds = [obj for obj in applied if obj.kind == "CustomResourceDefinition"]
        if crds:
            _log.info("waiting for CRDs to become Established", count=len(crds), timeout=crd_establish_timeout)
        for crd in crds:
            await _wait_established(crd, crd_establish_timeout)
        if cache is not None:
            for spec, version in unestablished:
                cache.record(spec, field_manager=field_manager, resource_version=version)
        if ready_seconds is not None:
            # Every probed object, skipped ones too: "unchanged" says nothing
            # about an API server that restarted since.
            dry_run = dry_runner(api, field_manager=field_manager)
            for spec in tier:
                await wait_object_effective(spec, dry_run, seconds=ready_seconds)

    if not prune:
        return

    await prune_generation(
        api,
        desired=desired,
        environment=environment,
        unit=unit,
        hand_applied=hand_applied,
        declared_units=declared_units,
        prune_kinds=prune_kinds,
        protect=protected,
        environment_label=environment_label,
        unit_label=unit_label,
        # This apply's own manager as well as the caller's. A unit applies as
        # the controller that takes its objects over, so a prune that only
        # knew the caller's manager would refuse to delete anything that unit
        # ever applied.
        delivery_managers={*delivery_managers, field_manager},
    )


async def prune_generation(  # noqa: PLR0913 -- every argument names part of a delete scope, and a dict would hide them
    api: Api,
    *,
    desired: Mapping[ObjectKey, type[APIObject]],
    environment: str,
    unit: str | None = None,
    hand_applied: Collection[str] = (),
    declared_units: Collection[str] | None = None,
    prune_kinds: Mapping[str, str] | None = None,
    protect: Collection[ObjectKey] = (),
    environment_label: str,
    unit_label: str,
    delivery_managers: Collection[str],
    dry_run: bool = False,
) -> list[Prunable]:
    """Delete what this environment holds and this generation does not, and return it.

    *dry_run* deletes nothing: the answer is what the same call without it deletes.

    *desired* maps every object the generation produced to the class it was
    applied through. **Built from the applied objects, never from the raw
    manifests**: a namespaced manifest that names no namespace resolves to
    the API's default namespace, so a key taken from the manifest would read
    ``none`` where the scan reads ``default``, and the object would be pruned on
    the next run.

    Separate from :func:`apply_and_prune` because two applies now share it -- the
    barrier one above, and the converging one in :mod:`~kappy.directapply` -- and the
    scope must not be able to drift between them.
    """
    classes = {_group_kind(cls): cls for cls in desired.values()}
    prune_kinds = prune_kinds or {}
    classes |= await _extra_classes(api, prune_kinds.items(), already=set(classes))
    names = {group_kind.kind for group_kind in classes} | set(prune_kinds)
    classes |= await _extra_classes(api, await _served_as(api, names), already=set(classes))
    selector = prune_selector(
        environment=environment,
        unit=unit,
        hand_applied=hand_applied,
        environment_label=environment_label,
        unit_label=unit_label,
    )
    # A dry run reports through its answer.
    log = _log.debug if dry_run else _log.info
    log("pruning", kinds=len(classes), selector=selector)
    prunable = await _prunable(
        api=api,
        selector=selector,
        classes=classes,
        desired=desired,
        protected=set(protect),
        unit_label=unit_label,
        delivery_managers=delivery_managers,
        log=log,
    )
    if not dry_run:
        for item in prunable:
            await _delete(item, api=api, declared_units=declared_units)
    return prunable


def _check_unit_labels(objects: list[Manifest], unit: str, unit_label: str) -> None:
    """Refuse an apply whose objects do not all belong to the unit it claims.

    A ``--target <name>`` apply prunes by ``unit_label=<name>``, so an object in
    its set that carries a different value -- or none -- is applied into a
    scope its own prune will never look at. Absent the label it is worse than
    orphaned: a whole-instance ``--prune`` excludes the hand-applied units by
    their label value, and ``notin`` matches an unlabelled object, so it takes
    the object as its own and deletes it.

    Nothing here should be reachable: easykubenix renders the label onto every
    object in a unit, and ``eval._raw_manifest_in_unit`` adds it to the one kind
    of object Nix never sees. This is the check that says so, and it fails
    with the object named rather than with a deletion two applies later.
    """
    wrong: list[str] = []
    for spec in objects:
        metadata = spec.get("metadata")
        labels = metadata.get("labels") if isinstance(metadata, dict) else None
        found = labels.get(unit_label) if isinstance(labels, dict) else None
        if found != unit:
            name = metadata.get("name", "<unnamed>") if isinstance(metadata, dict) else "<unnamed>"
            wrong.append(f"  {spec.get('kind', '<unknown>')}/{name}: {found!r}")
    if wrong:
        listed = "\n".join(wrong)
        msg = (
            f"these objects do not carry {unit_label}={unit!r}, which is the scope this apply prunes by:\n"
            f"{listed}\n"
            f"An object applied into a unit without the unit's label is deleted by the next "
            f"whole-instance prune, whose selector excludes hand-applied units by label value "
            f"and therefore matches an object carrying no unit label at all."
        )
        raise ValueError(msg)


def prune_selector(
    *,
    environment: str,
    unit: str | None,
    hand_applied: Collection[str] = (),
    environment_label: str,
    unit_label: str,
) -> str:
    """The label selector naming everything one apply is allowed to prune.

    Two scopes, and the difference between them is the deployment-unit label:

    - A ``--target X`` apply owns this environment's objects in that unit:
      ``ekn.dev/environment=E,ekn.dev/deployment-unit=X``.
    - A whole-instance apply (``unit is None``) owns this environment's objects
      except those of the units in *hand_applied*:
      ``ekn.dev/environment=E,ekn.dev/deployment-unit notin (bootstrap,cni)``.

    *hand_applied* names the units whose objects never reach
    ``kubernetes.generated`` -- each renders a whole nested instance, and only
    ``ekn kubeapply --target <name>`` applies it. They carry the environment
    label, because ``ekn`` applied them, so a whole-instance prune lists them,
    finds them absent from its own desired set, and deletes them. That is
    ArgoCD and the CNI. The caller builds the set by *inverting* the
    discriminator at easykubenix/kubernetes.nix:1249 -- every declared unit
    except the routing-only ones -- so a unit of a class nobody has written
    yet is excluded rather than pruned.

    ``notin`` also matches an object that carries no unit label at all, so
    this one clause replaces the ``!ekn.dev/deployment-unit`` it used to be and
    loses nothing. Measured on a live cluster (2026-09-17) rather than taken
    from the documentation, with a control object carrying no unit label,
    because the natural counts on that cluster are identical under both
    behaviours -- it has no unlabelled objects -- and a ``notin`` that did not
    subsume would silently narrow the scope to nothing while looking healthy.

    An empty *hand_applied* emits **no unit clause at all**, rather than an
    empty ``notin ()``, which the API server rejects: ``labels.NewRequirement``
    refuses ``in``/``notin`` with an empty value set. That is the ordinary shape
    for a config with no nested units, which is what ``ekn validate`` applies.

    Returned as a string rather than a dict because neither a set-based clause
    nor a not-exists clause has a dict form. ``kr8s`` passes a string selector
    through verbatim as ``labelSelector``.
    """
    if unit is not None:
        return f"{environment_label}={environment},{unit_label}={unit}"
    if not hand_applied:
        return f"{environment_label}={environment}"
    excluded = ",".join(sorted(hand_applied))
    return f"{environment_label}={environment},{unit_label} notin ({excluded})"


async def _served_as(api: Api, kinds: Collection[str]) -> list[tuple[str, str]]:
    """The ``(kind, apiVersion)`` of *kinds* in every API group that serves one of that name.

    An apply that holds no object of a group does not name it, and
    ``prune_kinds`` has one apiVersion per kind: neither says that a second
    group has the kind too.
    """
    if not kinds:
        return []
    return [
        (resource["kind"], resource["version"])
        for resource in await _discovery(api, uncached=False)
        # `deployments/scale` is a part of an object, not an object.
        if resource["kind"] in kinds and "/" not in resource["name"]
    ]


async def _extra_classes(
    api: Api,
    prune_kinds: Iterable[tuple[str, str]],
    *,
    already: set[GroupKind],
) -> dict[GroupKind, type[APIObject]]:
    """Resolve each ``(kind, apiVersion)`` of *prune_kinds* this apply did not already touch.

    A kind the cluster does not serve is skipped. ``apiMappings`` is what the
    configuration knows; a cluster that never had the CRD is the ordinary
    case, not a reason to abandon a prune whose apply half already ran.
    """
    resolved: dict[GroupKind, type[APIObject]] = {}
    for kind, api_version in prune_kinds:
        group_kind = GroupKind(api_version.rpartition("/")[0], kind)
        if group_kind in already or group_kind in resolved:
            continue
        try:
            resolved[group_kind] = type(await build_object({"kind": kind, "apiVersion": api_version}, api))
        except KindNotServedError:
            _log.debug("not scanning unserved kind", kind=kind, api_version=api_version)
    return resolved


def _delivered_by(metadata: Mapping[str, JsonValue], delivery_managers: Collection[str]) -> bool:
    """True when something that delivers configuration applied this object.

    An object no delivery manager has ever touched was not put there by us,
    whatever labels it carries, so removing it from the configuration cannot
    be what its presence means.
    """
    entries = metadata.get("managedFields")
    if not isinstance(entries, list):
        return False
    return any(isinstance(entry, dict) and entry.get("manager") in delivery_managers for entry in entries)


def _unit_of(metadata: Mapping[str, JsonValue], unit_label: str) -> str | None:
    labels = metadata.get("labels")
    unit = labels.get(unit_label) if isinstance(labels, dict) else None
    return unit if isinstance(unit, str) else None


PRUNE_OPT_OUT_ANNOTATION: Final = "kappy.dev/no-prune"
"""Set on an object to keep a prune away from it: the object outlives its declaration.

For an object whose delete destroys data a controller holds elsewhere, such as an
ObjectBucketClaim whose StorageClass reclaims Delete: the claim goes, the bucket and
every object in it go too. ArgoCD's ``Prune=false`` sync option does the same there.
"""


def _opts_out_of_prune(metadata: Mapping[str, JsonValue]) -> bool:
    annotations = metadata.get("annotations")
    return isinstance(annotations, dict) and PRUNE_OPT_OUT_ANNOTATION in annotations


def _owner(metadata: Mapping[str, JsonValue]) -> str | None:
    """The controller that owns the object, if any -- and therefore why not to
    delete it.

    An object with ``ownerReferences`` was created by something that is still
    running, so deleting it is either churn (the owner recreates it) or a
    loss. The case that forces the rule is an External Secrets Operator
    Secret: on nixlab2 all eight carry ``ownerReferences: [ExternalSecret]``
    and hold the only copy of every Harbor and oauth2-proxy credential.

    A hard rule and not a flag. Those eight stay out of prune scope today
    only because ESO does not copy ``ekn.dev/environment`` into what it
    materialises -- someone else's template, which can start copying it at
    any time. This guard does not depend on that one holding.

    **Kept as defence in depth, not because it was shown to be necessary.**
    Simulated against every object in scope on nixlab2 (2026-09-17), this
    check alone left 7 of 15 candidates and ``_delivered_by`` alone left 1 --
    every object this one catches, that one catches too. The case it would
    cover on its own is an object the engine applied, and so carries a
    delivery manager, that a controller later adopted with an
    ownerReference. Plausible; that cluster does not contain one.
    """
    refs = metadata.get("ownerReferences")
    if not isinstance(refs, list) or not refs:
        return None
    first = refs[0]
    if not isinstance(first, dict):
        return "<unknown>"
    return f"{first.get('kind', '<unknown>')}/{first.get('name', '<unnamed>')}"


_NO_LIST_VERB = frozenset({404, 405})
"""What the API server answers for a served kind that cannot be listed.

Seven of them on a stock cluster, all reached through ``apiMappings``:
``Binding`` and ``LocalSubjectAccessReview`` answer ``404 NotFound``, and
``SelfSubjectAccessReview``, ``SelfSubjectReview``, ``SelfSubjectRulesReview``,
``SubjectAccessReview`` and ``TokenReview`` answer ``405 MethodNotAllowed``.

:exc:`KindNotServedError` does not cover these: discovery resolves every one of
them, so ``_extra_classes`` builds a class happily and the failure only
arrives at the LIST. Measured on nixlab2, 2026-09-17.
"""

_LIST_NOT_YET = frozenset({429, 503})
"""What the API server answers for a kind it serves but cannot list yet.

On a fresh cluster the prune's first LIST of a kind whose
CustomResourceDefinition appeared seconds earlier answers ``429`` "storage
is (re)initializing", ``retryAfterSeconds: 1``. On airlab, 2026-11-04, these
were twelve Cilium kinds, whose CRDs Cilium's operator installs while the
apply runs; each listed on the second try. nixidae/nixidae#1176.
"""

PRUNE_LIST_RETRY_SECONDS = 60.0
"""How long one kind's prune scan keeps retrying a ``_LIST_NOT_YET`` answer."""

PRUNE_ACCEPT: Final = "application/json;as=PartialObjectMetadataList;g=meta.k8s.io;v=v1,application/json"
"""What the prune's LIST asks for: metadata, which is all its guards read.

On sg1 the 275 CRDs are 17 MB as objects and 470 KB as metadata, and kr8s
took 2.1 s to build objects from the former (nixidae/nixidae#1755). A server
that cannot answer the metadata form sends whole objects, whose ``metadata``
reads the same.
"""

LIST_CONCURRENCY: Final = 8
"""LISTs a prune scan or a sweep has in flight at once.

One LIST against sg1 costs two round trips, 18 ms, and the server work is
small: 345 kinds one at a time took 8.1 s of an unchanged deploy
(nixidae/nixidae#1755).
"""


async def each_bounded[K, T](
    keys: Sequence[K],
    fetch: Callable[[K], Awaitable[T]],
    *,
    limit: int = LIST_CONCURRENCY,
) -> list[T]:
    """*fetch* of every key, at most *limit* at once, the answers in key order.

    The first failure cancels the rest and is raised as itself, not inside an
    ``ExceptionGroup``: callers catch ``kr8s.ServerError``, and a group passes
    through every such handler.
    """
    answers: dict[int, T] = {}
    limiter = anyio.CapacityLimiter(limit)

    async def one(index: int, key: K) -> None:
        async with limiter:
            answers[index] = await fetch(key)

    try:
        async with anyio.create_task_group() as group:
            for index, key in enumerate(keys):
                group.start_soon(one, index, key)
    except ExceptionGroup as failed:
        first = failed.exceptions[0]
        raise first from first.__cause__
    return [answers[index] for index in range(len(keys))]


INITIAL_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 15.0

RETRY_JITTER = 0.25
"""The most a jittered wait adds, as a fraction of the wait.

Only ever added. A wait under the server's ``retryAfterSeconds`` is one it
asked us not to make.
"""


def backoff(attempt: int) -> float:
    return min(INITIAL_BACKOFF_SECONDS * (2.0**attempt), MAX_BACKOFF_SECONDS)


def wait_before_retrying(attempt: int, asked_by_server: float | None) -> float:
    """How long to leave a refused request alone before sending it again.

    **The server's own answer wins when it gives one.** ``retryAfterSeconds``
    arrives with a 429 and with a 503 from ``Timeout``/``ServerTimeout``, and it
    is the API server saying how long it needs. Coming back sooner is what it
    is asking us not to do, so this takes the longer of the two rather than
    the backoff curve's guess.

    :data:`MAX_BACKOFF_SECONDS` does not cap it. A cap on our own guess is
    sensible; a cap on an instruction is just ignoring the instruction more
    politely.
    """
    guess = backoff(attempt)
    return guess if asked_by_server is None else max(guess, asked_by_server)


def retry_after_seconds(exc: kr8s.ServerError) -> float | None:
    """The ``Status.details.retryAfterSeconds`` the API server sent, if any."""
    response = exc.response
    if response is None:
        return None
    try:
        body: JsonValue = response.json()
    except ValueError:
        return None
    details = body.get("details") if isinstance(body, dict) else None
    seconds = details.get("retryAfterSeconds") if isinstance(details, dict) else None
    return float(seconds) if isinstance(seconds, int | float) else None


async def list_when_ready[T](  # noqa: PLR0913 -- the request, its budget, and three injected seams
    request: Callable[[], Awaitable[T]],
    *,
    deadline: float,
    kind: str,
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
    clock: Callable[[], float] = anyio.current_time,
    jitter: Callable[[], float] = random.random,
) -> T:
    """*request*, sent again while the API server answers ``_LIST_NOT_YET``.

    Each wait is :func:`wait_before_retrying`, plus up to :data:`RETRY_JITTER` of it so
    that kinds refused together are not all asked again in the same instant.
    *deadline* is on *clock*'s scale; a wait that would end past it raises the
    last answer instead. Every other error is raised at once. The answer
    names no event to wait on, so this polls.
    """
    attempt = 0
    while True:
        try:
            return await request()
        except kr8s.ServerError as exc:
            status = None if exc.response is None else exc.response.status_code
            if status not in _LIST_NOT_YET:
                raise
            wait = wait_before_retrying(attempt, retry_after_seconds(exc)) * (1.0 + RETRY_JITTER * jitter())
            if clock() + wait > deadline:
                raise
            _log.info("listing again when the API server asks", kind=kind, status=status, seconds=round(wait, 1))
            await sleep(wait)
            attempt += 1


async def _list_for_prune(  # noqa: PLR0913 -- the listing, plus the three seams `list_when_ready` takes
    api: Api,
    cls: type[APIObject],
    *,
    selector: str,
    kind: str,
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
    clock: Callable[[], float] = anyio.current_time,
    jitter: Callable[[], float] = random.random,
) -> list[dict[str, JsonValue]]:
    """The metadata of everything of one kind inside the prune scope.

    Wraps only the listing, never the deletes that follow it: a kind that
    cannot be listed is ordinary, and a delete that fails is not. A
    ``_LIST_NOT_YET`` answer is retried for up to :data:`PRUNE_LIST_RETRY_SECONDS`.

    Metadata and no kr8s objects: building one takes 0.55 ms, and sg1's
    prune lists 2769 (:data:`PRUNE_ACCEPT`). The read is a quorum read, never the
    cache's ``resourceVersion=0``: a delete is decided on it.
    """

    async def listed() -> list[dict[str, JsonValue]]:
        async with api.call_api(
            method="GET",
            version=cls.version,
            url=cls.endpoint,
            params={"labelSelector": selector},
            headers={"Accept": PRUNE_ACCEPT},
        ) as response:
            payload: JsonValue = response.json()
        items = payload.get("items") if isinstance(payload, dict) else None
        return [
            metadata
            for item in (items if isinstance(items, list) else [])
            if isinstance(item, dict) and isinstance(metadata := item.get("metadata"), dict)
        ]

    try:
        return await list_when_ready(
            listed,
            deadline=clock() + PRUNE_LIST_RETRY_SECONDS,
            kind=kind,
            sleep=sleep,
            clock=clock,
            jitter=jitter,
        )
    except kr8s.ServerError as exc:
        status = None if exc.response is None else exc.response.status_code
        if status not in _NO_LIST_VERB:
            raise
        _log.debug("not scanning kind with no list verb", kind=kind, status=status)
        return []


class Prunable(NamedTuple):
    """A live object that a prune deletes."""

    key: ObjectKey
    cls: type[APIObject]
    namespace: str | None
    """As listed: *key* also says ``none`` for a cluster-scoped object."""
    unit: str | None
    """The deployment unit its label names."""


async def _prunable(  # noqa: PLR0913 -- one caller, and every argument is state that caller built
    *,
    api: Api,
    selector: str,
    classes: Mapping[GroupKind, type[APIObject]],
    desired: Mapping[ObjectKey, type[APIObject]],
    protected: set[ObjectKey],
    unit_label: str,
    delivery_managers: Collection[str],
    log: Callable[..., None],
) -> list[Prunable]:
    """The live objects in this run's prune scope that it did not produce.

    See :func:`prune_selector` for the scope. Every kind is listed,
    :data:`LIST_CONCURRENCY` at once, before this answers: a LIST that fails
    deletes nothing.
    """

    async def scan(group_kind: GroupKind) -> list[dict[str, JsonValue]]:
        return await _list_for_prune(api, classes[group_kind], selector=selector, kind=group_kind.kind)

    found: list[Prunable] = []
    uids: set[JsonValue] = set()
    kinds = sorted(classes, key=lambda group_kind: (group_kind.kind, group_kind.group))
    for group_kind, listed in zip(kinds, await each_bounded(kinds, scan), strict=True):
        kind = group_kind.kind
        for metadata in listed:
            # Two groups that serve the same objects list each of them twice.
            uid = metadata.get("uid")
            if uid is not None and uid in uids:
                continue
            uids.add(uid)
            namespace, name = metadata.get("namespace"), metadata.get("name")
            if not isinstance(name, str):
                continue
            namespace = namespace if isinstance(namespace, str) else None
            # The loop's `kind`, never the item's: a metadata LIST reports
            # `PartialObjectMetadata` for every item, and a key that differs
            # from the one `desired` holds prunes the object.
            key = ObjectKey(namespace or CLUSTER_SCOPED, kind, name)
            # Without the group: some kinds, `Event` for one, are the same
            # objects in two groups. So a stale object stays while the other
            # group's object of the same name is applied.
            if key in desired:
                if _group_kind(desired[key]) != group_kind:
                    log(
                        "keeping object with the name of an applied one in another API group",
                        kind=kind,
                        namespace=namespace,
                        name=name,
                        api_version=classes[group_kind].version,
                    )
                continue
            if key in protected:
                # Absent from `desired` and still not ours to delete.
                # See `protect` on `apply_and_prune`.
                log("keeping protected object", kind=kind, namespace=namespace, name=name)
                continue
            if _opts_out_of_prune(metadata):
                log("keeping object that opts out of prune", kind=kind, namespace=namespace, name=name)
                continue
            owner = _owner(metadata)
            if owner is not None:
                log("keeping owned object", kind=kind, namespace=namespace, name=name, owner=owner)
                continue
            if not _delivered_by(metadata, delivery_managers):
                # Carries our labels and was never applied by us: a
                # controller-generated child that inherited them from its
                # parent. See the note on `delivery_managers` above.
                log("keeping object we never applied", kind=kind, namespace=namespace, name=name)
                continue
            found.append(Prunable(key, classes[group_kind], namespace, _unit_of(metadata, unit_label)))
    return found


async def _delete(item: Prunable, *, api: Api, declared_units: Collection[str] | None) -> None:
    """Delete one object that a prune selected.

    *declared_units* is every unit the configuration declares, and is only
    read to warn. Deleting an object of a unit the configuration no longer
    names is correct -- it is what removing a unit means -- but it is also
    one line of config away from deleting ArgoCD and the CNI. ``None``
    means the caller holds no such registry, and warns about nothing.
    """
    kind, name, cls, namespace = item.key.kind, item.key.name, item.cls, item.namespace
    if declared_units is not None and item.unit is not None and item.unit not in declared_units:
        _log.warning(
            "pruning an object of a unit this configuration no longer declares",
            kind=kind,
            namespace=namespace,
            name=name,
            unit=item.unit,
        )
    _log.info("pruning", kind=kind, namespace=namespace, name=name)
    # Background, as `kubectl delete` sends: a Job's server default is
    # `orphan`, which left its Pods behind (nixidae/nixidae#1264).
    await cls(
        {"apiVersion": cls.version, "kind": cls.kind, "metadata": {"name": name, "namespace": namespace}},
        api=api,
    ).delete(propagation_policy="Background")


__all__ = [
    "DEFAULT_BARRIER_PRIORITY",
    "LIST_CONCURRENCY",
    "PRUNE_OPT_OUT_ANNOTATION",
    "ApplyCache",
    "Manifest",
    "Prunable",
    "Resource",
    "api_object_key",
    "apply_and_prune",
    "apply_one",
    "barriers",
    "build_object",
    "discover",
    "each_bounded",
    "field_manager_for",
    "list_when_ready",
    "prune_generation",
    "prune_selector",
    "raw_manifest",
    "raw_metadata",
    "resource_version",
    "ssa_apply",
    "wait_before_retrying",
    "with_environment_label",
]
