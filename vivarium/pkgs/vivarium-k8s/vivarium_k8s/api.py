"""The cluster's API, from the host, through kr8s.

``bring_up`` writes the kubeconfig that ``cluster`` reads. What is done to a
node itself (crictl, systemctl, its files) goes through the guest's agent.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import kr8s
import kr8s.asyncio
import yaml
from kr8s.asyncio.objects import APIObject, DaemonSet, Deployment, Node, Pod, new_class, object_from_spec
from vivarium_runner.machine import Machine

from .waits import READY_TIMEOUT, until

# An object as the API server returns it: its shape is the kind's.
type Manifest = dict[str, Any]

FIELD_MANAGER = "vivarium"

CALL_TIMEOUT = 30
"""Seconds for one request. A test can take the API server down, and a
request with no bound then hangs the check that ``until`` polls, so ``until``
never reports what it saw."""

NOT_FOUND = 404
CONFLICT = 409
TOO_MANY_REQUESTS = 429
"""What an eviction gets while a PodDisruptionBudget refuses it."""

MIRROR = "kubernetes.io/config.mirror"
"""The annotation of a static pod's mirror, which only its kubelet can delete."""


async def connect(kubeconfig: Path | Manifest, namespace: str = "default") -> kr8s.asyncio.Api:
    """The API server that *kubeconfig*, a file or its content, names."""
    # kr8s takes the content too, and its annotation names only a path.
    source = str(kubeconfig) if isinstance(kubeconfig, Path) else cast(str, kubeconfig)
    return await kr8s.asyncio.api(
        kubeconfig=source, namespace=namespace, field_manager=FIELD_MANAGER, timeout=CALL_TIMEOUT
    )


def status_code(error: kr8s.ServerError) -> int | None:
    """The HTTP status the API server answered with, if it answered."""
    return None if error.response is None else error.response.status_code


def raw(obj: APIObject) -> Manifest:
    """The object as the API server returned it, for the fields kr8s has no name for."""
    # kr8s types `raw` as a Box, whose methods carry no types.
    return cast(Manifest, obj.raw)


async def listed[T: APIObject](kind: type[T], api: kr8s.asyncio.Api, **kwargs: Any) -> list[T]:  # noqa: ANN401 -- kr8s' own `get` keywords
    """Every object of *kind* that kr8s' ``get`` finds with *kwargs*, such as a namespace or a selector."""
    return [cast(T, obj) async for obj in kind.list(api=api, **kwargs)]


async def find[T: APIObject](kind: type[T], name: str, api: kr8s.asyncio.Api, namespace: str | None = None) -> T | None:
    """The object, or ``None``: asked once, where ``APIObject.get`` asks for two seconds."""
    async for obj in api.get(kind, name, namespace=namespace):
        return cast(T, obj)
    return None


async def as_object(api: kr8s.asyncio.Api, spec: Manifest) -> APIObject:
    """The object *spec* describes, with the plural and scope the server gives."""
    try:
        return object_from_spec(spec, api=api)
    except KeyError:
        pass
    kind, version = spec["kind"], spec["apiVersion"]
    # The shape `lookup_kind` parses: a group after a dot, a bare version after a slash.
    _, plural, namespaced = await api.lookup_kind(f"{kind}.{version}" if "/" in version else f"{kind}/{version}")
    cls = new_class(kind, version=version, namespaced=namespaced, plural=plural)
    return cls(spec, api=api)


async def apply(api: kr8s.asyncio.Api, spec: Manifest) -> APIObject:
    """Server-side apply, as one field manager.

    Server-side so that a field the next apply leaves out goes. A merge
    patch keeps it.
    """
    obj = await as_object(api, spec)
    await obj.apply(server_side=True, force_conflicts=True)
    return obj


def manifests(text: str) -> list[Manifest]:
    """The objects in YAML *text*, in its order, each ``List`` as its items."""
    found: list[Manifest] = []
    for document in yaml.safe_load_all(text):
        if document is None:
            continue
        found += document["items"] if document["kind"].endswith("List") and "items" in document else [document]
    return found


async def apply_all(api: kr8s.asyncio.Api, specs: str | Iterable[Manifest]) -> list[APIObject]:
    """Apply *specs*, objects or YAML text, one at a time and in their order.

    As kubectl does. kr8s' own ``apply`` of a list sends them all at once, and
    a namespaced object then races its Namespace.
    """
    return [await apply(api, spec) for spec in (manifests(specs) if isinstance(specs, str) else specs)]


async def delete(obj: APIObject, cp: Machine, timeout: float = READY_TIMEOUT) -> None:
    """Delete *obj* and wait until the API server no longer has it, as
    ``kubectl delete`` does. One that is gone already is no error.

    ``Background`` propagation: the API's default for a Job orphans its pods,
    and an orphaned pod keeps its volumes mounted.
    """

    async def asked() -> tuple[bool, str]:
        with contextlib.suppress(kr8s.NotFoundError):  # Gone already, which is what was asked for.
            await obj.delete(propagation_policy="Background")
        return True, "asked"

    async def gone() -> tuple[bool, str]:
        try:
            await obj.refresh()
        except kr8s.NotFoundError:
            return True, "gone"
        return False, f"{obj.kind}/{obj.name} is still there"

    await until(f"the API server to take the delete of {obj.kind}/{obj.name}", asked, timeout, cp)
    await until(f"{obj.kind}/{obj.name} to be deleted", gone, timeout, cp)


async def logs(pod: Pod, container: str | None = None, **kwargs: Any) -> str:  # noqa: ANN401 -- `Pod.logs` keywords
    """The log of *pod*, or of its *container*, as text. *kwargs* are those of kr8s' ``Pod.logs``."""
    return "\n".join([line async for line in pod.logs(container=container, **kwargs)])


async def run_in(pod: Pod, *command: str, container: str | None = None) -> tuple[bool, str]:
    """Run *command* in *pod*: whether it exited 0, and what it printed."""
    done = await pod.exec(list(command), container=container, check=False)
    return done.returncode == 0, (done.stdout + done.stderr).decode(errors="replace").strip()


def condition(obj: Manifest, kind: str) -> bool:
    """Whether *obj*'s status condition *kind* is True."""
    # A fresh CustomResourceDefinition has `conditions: null`.
    conditions: list[Manifest] = obj.get("status", {}).get("conditions") or []
    return any(c["type"] == kind and c["status"] == "True" for c in conditions)


async def wait_for_condition(obj: APIObject, kind: str, cp: Machine, timeout: float = READY_TIMEOUT) -> None:
    """Wait until *obj* has the status condition *kind*, as ``kubectl wait --for=condition`` does."""

    async def met() -> tuple[bool, str]:
        await obj.refresh()
        return condition(raw(obj), kind), json.dumps(raw(obj).get("status", {}))

    await until(f"{obj.kind}/{obj.name} to be {kind}", met, timeout, cp)


def pod_state(pod: Manifest) -> str:
    """The STATUS column of ``kubectl get pods``: a pod being deleted, a reason, or the phase."""
    if pod["metadata"].get("deletionTimestamp"):
        return "Terminating"
    status = pod.get("status", {})
    for s in status.get("initContainerStatuses", []):
        state = s.get("state", {})
        if reason := state.get("waiting", {}).get("reason"):
            return f"Init:{reason}"
        if state.get("terminated", {}).get("exitCode", 0) != 0:
            return f"Init:{state['terminated'].get('reason', 'Error')}"
    for s in status.get("containerStatuses", []):
        state = s.get("state", {})
        if reason := state.get("waiting", {}).get("reason") or state.get("terminated", {}).get("reason"):
            return str(reason)
    return str(status.get("phase", "Unknown"))


def pod_ready(pod: Manifest) -> str:
    """The READY column: containers ready, of all of them."""
    statuses = pod.get("status", {}).get("containerStatuses", [])
    return f"{sum(1 for s in statuses if s.get('ready'))}/{len(pod['spec']['containers'])}"


def pod_summary(pods: Sequence[Pod]) -> str:
    """The pods as ``kubectl get pods`` lists them, with the clocks taken out.

    :func:`until` reports how long its evidence has been *unchanged*, and that
    figure is the one that separates slow from stuck. AGE and RESTARTS both
    carry a time, so evidence built from them changes every poll and the
    answer is always "0s unchanged" -- a stuck-detector that cannot detect
    anything.

    Name, ready count and status. Those change when something happens, and
    only then.
    """
    rows = [raw(p) for p in pods]
    return " | ".join(f"{p['metadata']['name']}={pod_ready(p)} {pod_state(p)}" for p in rows) or "no pods"


async def wait_for_pods(
    api: kr8s.asyncio.Api,
    cp: Machine,
    label_selector: str | Mapping[str, str] | None = None,
    *,
    field_selector: str | Mapping[str, str] | None = None,
    namespace: str = "kube-system",
    timeout: float = READY_TIMEOUT,
) -> list[Pod]:
    """Wait until the selectors match a pod, and every pod they match is Ready."""
    found: list[Pod] = []

    async def check() -> tuple[bool, str]:
        found[:] = await listed(
            Pod, api, namespace=namespace, label_selector=label_selector, field_selector=field_selector
        )
        return bool(found) and all(condition(raw(pod), "Ready") for pod in found), pod_summary(found)

    await until(f"pods {label_selector or field_selector or 'in ' + namespace}", check, timeout, cp)
    return found


async def wait_for_pod(api: kr8s.asyncio.Api, cp: Machine, name: str, namespace: str = "default") -> Pod:
    """The pod *name*, once it is Ready."""
    [pod] = await wait_for_pods(api, cp, field_selector={"metadata.name": name}, namespace=namespace)
    return pod


def rolled_out(obj: Manifest) -> bool:
    """``kubectl rollout status`` for a Deployment or a DaemonSet: every pod is the new one, and available."""
    status = obj.get("status", {})
    if status.get("observedGeneration", 0) < obj["metadata"]["generation"]:
        return False
    if obj["kind"] == "DaemonSet":
        want = status.get("desiredNumberScheduled", 0)
        return bool(status.get("updatedNumberScheduled", 0) == want and status.get("numberAvailable", 0) == want)
    want = obj["spec"].get("replicas", 1)
    updated = status.get("updatedReplicas", 0)
    return bool(
        updated == want and status.get("replicas", 0) == updated and status.get("availableReplicas", 0) == updated
    )


async def wait_rolled_out(obj: DaemonSet | Deployment, cp: Machine, timeout: float = READY_TIMEOUT) -> None:
    """Wait until every pod of *obj* is the new one and available, as ``kubectl rollout status`` does."""

    async def done() -> tuple[bool, str]:
        await obj.refresh()
        return rolled_out(raw(obj)), json.dumps(raw(obj).get("status", {}))

    await until(f"{obj.kind}/{obj.name} to roll out", done, timeout, cp)


async def edit_taints(
    api: kr8s.asyncio.Api, cp: Machine, name: str, edit: Callable[[list[Manifest]], list[Manifest]]
) -> bool:
    """Give the Node *name* what *edit* makes of its taints; whether that changed them.

    With the resourceVersion the taints were read at, so that a taint
    another writer adds meanwhile (the node lifecycle controller's) is not
    lost: the list is replaced whole.
    """

    async def edited() -> tuple[bool, bool | str]:
        node = raw(await Node.get(name, api=api))
        present: list[Manifest] = list(node["spec"].get("taints", []))
        wanted = edit(present)
        if wanted == present:
            return True, False
        version = node["metadata"]["resourceVersion"]
        try:
            await Node(name, api=api).patch({"metadata": {"resourceVersion": version}, "spec": {"taints": wanted}})
        except kr8s.ServerError as error:
            if status_code(error) != CONFLICT:
                raise
            return False, "the Node changed meanwhile"
        return True, True

    return await until(f"the taints of {name}", edited, READY_TIMEOUT, cp) is True


def evictable(pod: Manifest) -> bool:
    """Whether a drain moves *pod*: a DaemonSet's comes straight back, and a
    static pod's mirror is only a picture of it."""
    metadata = pod["metadata"]
    owners = metadata.get("ownerReferences", [])
    return MIRROR not in metadata.get("annotations", {}) and not any(
        owner["kind"] == "DaemonSet" and owner.get("controller") for owner in owners
    )


async def _evict(api: kr8s.asyncio.Api, pod: Manifest) -> str | None:
    """Ask for *pod*'s eviction; the reason it was refused for now, if it was."""
    name, namespace = pod["metadata"]["name"], pod["metadata"]["namespace"]
    eviction = {
        "apiVersion": "policy/v1",
        "kind": "Eviction",
        "metadata": {"name": name, "namespace": namespace},
        # Not another pod that took the name.
        "deleteOptions": {"preconditions": {"uid": pod["metadata"]["uid"]}},
    }
    try:
        async with api.call_api(
            "POST", version="v1", namespace=namespace, url=f"pods/{name}/eviction", content=json.dumps(eviction)
        ):
            return None
    except kr8s.ServerError as error:
        if status_code(error) == NOT_FOUND:
            return None
        # A conflict is another pod under the name: the next listing has its uid.
        if status_code(error) in (CONFLICT, TOO_MANY_REQUESTS):
            return str(error)
        raise


async def drain(api: kr8s.asyncio.Api, cp: Machine, name: str, timeout: float = 120) -> None:
    """Cordon the Node *name* and evict its pods, as ``kubectl drain
    --ignore-daemonsets --delete-emptydir-data --force`` does. A
    PodDisruptionBudget is obeyed until *timeout*."""
    await Node(name, api=api).cordon()
    asked: set[str] = set()

    async def empty() -> tuple[bool, str]:
        pods = [raw(pod) for pod in await listed(Pod, api, namespace=kr8s.ALL, field_selector=f"spec.nodeName={name}")]
        left = [pod for pod in pods if evictable(pod)]
        refused = []
        for pod in left:
            if pod["metadata"]["uid"] in asked:
                continue
            if (reason := await _evict(api, pod)) is None:
                asked.add(pod["metadata"]["uid"])
            else:
                refused.append(reason)
        return not left, "; ".join([*(f"{pod['metadata']['name']}: {pod_state(pod)}" for pod in left), *refused])

    await until(f"{name} to drain", empty, timeout, cp)


async def retry[T](what: str, call: Callable[[], Awaitable[T]], cp: Machine, timeout: float = READY_TIMEOUT) -> T:
    """*call*'s result, asked again while the API server gives no answer: a
    webhook that is not up yet, an etcd member that joins."""

    async def once() -> tuple[bool, T]:
        return True, await call()

    return await until(what, once, timeout, cp)
