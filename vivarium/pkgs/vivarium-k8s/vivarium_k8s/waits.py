"""The one poll loop a cluster test has, and the report it makes when it gives up."""

from __future__ import annotations

import json
import shlex
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, cast

import httpx
import kr8s
from vivarium_runner.machine import Machine

# These are stuck-detectors, and that is the only thing they are.
#
# Nothing here is slow.  A guest is a process, its store is the host's, and
# every image was imported before kubelet started -- so there is nothing to
# compile, nothing to pull and nothing to fetch.  A control plane that is
# working is serving inside a couple of minutes.
#
# Not 30, 20 and 15 minutes, on the theory that a failure here is "nearly
# always slowness rather than breakage".  That theory makes a bug look like a
# delay: a stuck kubeadm and a slow one are indistinguishable for half an
# hour, and the half hour is spent either way.  Short deadlines
# turn the same bug into a report with the pod list, the events, kubelet,
# containerd and the pod logs attached.
#
# If one of these fires on something that was genuinely still working, the
# answer is to find out what took the time and fix that -- not to raise the
# number.
INIT_TIMEOUT = 5 * 60
JOIN_TIMEOUT = 5 * 60
READY_TIMEOUT = 5 * 60

# A systemd unit reaching `active`.  Same reasoning, and the same number:
# these units start local programs against local files.
UNIT_TIMEOUT = 5 * 60

# A check is a request or two, some milliseconds. At 10 s the sleep was the
# run: nixkube's chaos phase spent 53 of 594 s in commands, and each of its
# five waits per scenario rounded up to the next 10 s.
POLL = 1

# How often `until` says what it is still waiting for.
_SAY_EVERY = 30

_SERVER_ERROR = 500
"""The first HTTP status that is the server's fault, and may pass."""

_FORBIDDEN = 403
_ADMIN_REFUSED = 'User "kubernetes-admin" cannot '
"""What RBAC says to kubeadm's admin, who may do everything: the API server
has just started and has not read its roles. An admission webhook's 403
says something else, and is an answer."""


def unanswered(error: BaseException) -> bool:
    """Whether *error* says that the API server gave no verdict: it is away, it
    timed out, it failed itself, or it has not read its roles yet. Any other
    4xx is an answer. kr8s sends a drain's evictions from a task group, so
    several errors come as one group."""
    if isinstance(error, BaseExceptionGroup):
        return all(unanswered(each) for each in error.exceptions)
    if isinstance(error, kr8s.ServerError):
        response = error.response
        if response is not None and response.status_code == _FORBIDDEN:
            return _ADMIN_REFUSED in str(error)
        return response is None or response.status_code >= _SERVER_ERROR
    return isinstance(error, (httpx.TransportError, kr8s.APITimeoutError))


async def until[T](
    what: str,
    check: Callable[[], Awaitable[tuple[bool, T]]],
    timeout: float,
    machine: Machine,
) -> T:
    """Poll *check* until it says yes; returns what it last saw.

    *check* returns ``(done, evidence)``.  The evidence is reported on
    both paths, because "timed out waiting for nodes" on its own says
    nothing about which node was not ready.

    An API server that gives *check* no answer (:func:`unanswered`) is a
    "not yet", with the error as the evidence: an etcd member joining, a
    static pod restarting and a webhook starting each take one away for a
    moment.

    It is also reported while waiting, so that a watcher can tell a slow
    thing from a stopped one without waiting for the deadline.

    The report names how long the evidence has been *unchanged*, which is
    the number that says whether anything is happening.  A pod that goes
    Pending -> ContainerCreating -> Running is working; the same three
    words for four minutes are not, and the elapsed clock alone cannot
    tell them apart.  That figure is in the failure too: "stuck for 290s"
    and "still moving, just slow" are different bugs and want different
    fixes.

    Timed as one step by ``Machine.until``, because this is the only poll
    loop a cluster test has and it is most of the run: measured on
    nixkube's nine scenarios, 632 of 786 seconds were in here.
    """
    started = time.monotonic()
    said: float | None = None
    seen: object = None
    changed = started

    async def step() -> tuple[T] | None:
        nonlocal said, seen, changed
        evidence: object
        try:
            done, found = await check()
        except (kr8s.ServerError, kr8s.APITimeoutError, httpx.TransportError, ExceptionGroup) as error:
            if not unanswered(error):
                raise
            evidence = f"the API server did not answer: {error!r}"
        else:
            # A 1-tuple, so a check that is done with `None` as its evidence
            # still ends the wait.
            if done:
                return (found,)
            evidence = found
        now = time.monotonic()
        if evidence != seen:
            seen = evidence
            changed = now
        if said is None or now - said >= _SAY_EVERY:
            said = now
            first = str(evidence).strip().splitlines()[:1]
            machine.say(
                f"[{machine.name}] {what}: {int(now - started)}s elapsed, "
                f"{int(now - changed)}s unchanged, {int(started + timeout - now)}s left"
                + (f" -- {first[0]}" if first else "")
            )
        return None

    async def stuck() -> str:
        return (
            f"the last {int(time.monotonic() - changed)}s with nothing changing.\n"
            f"Nothing here is slow enough for this to be patience: the images "
            f"are on the node and the store is the host's. Something is "
            f"stuck.\n{seen}\n" + await diagnose(machine)
        )

    (result,) = await machine.until(what, step, timeout, POLL, evidence=stuck)
    return result


def tail(text: str, lines: int) -> str:
    """The last *lines* lines of *text*."""
    return "\n".join(text.splitlines()[-lines:])


def not_running(listing: str) -> list[tuple[str, str]]:
    """Namespace and name of each pod that is neither Running nor finished,
    in the JSON of ``kubectl get pods``. No JSON, no pods."""
    try:
        # A PodList, read by key.
        pods = cast(dict[str, Any], json.loads(listing)).get("items", [])
    except json.JSONDecodeError:
        return []
    return [
        (pod["metadata"]["namespace"], pod["metadata"]["name"])
        for pod in pods
        if pod.get("status", {}).get("phase") not in ("Running", "Succeeded")
    ]


async def unscheduled(vm: Machine) -> str:
    """The events, and a describe of every pod that is not Running.

    **A pod that never leaves Pending leaves no other trace.** It starts no
    container, so ``crictl ps -a`` does not list it; it writes no pod log, so
    the log dump below is empty for it; and the kubelet never sees it, so
    its journal says nothing either. The reason is the scheduler's, and the
    scheduler writes it to an Event and to ``describe``.

    Measured on nixkube's ``test-qemu-ci-cache``: two runs reported
    ``pynixd-0: Pending`` for 300s each, and everything this function did not
    yet collect said nothing at all about it.

    The node's own kubectl, not kr8s from the host: a report about a
    cluster in trouble must not depend on the host's forward. ``execute``
    and not ``succeed``, since a diagnostic must never be the thing that
    fails.
    """
    events = await vm.execute("kubectl get events --all-namespaces --sort-by=.lastTimestamp 2>&1")
    listing = await vm.execute("kubectl get pods --all-namespaces --output json")
    report = [tail(events.stdout, 60)]
    for namespace, name in not_running(listing.stdout):
        said = await vm.execute(f"kubectl describe pod --namespace {namespace} {name} 2>&1")
        report.append(tail(said.stdout, 30))
    return "\n\n".join(report)


def by_owner(paths: Sequence[str]) -> tuple[list[str], list[str]]:
    """Pod log *paths*, as a test's own and the control plane's."""
    system = [path for path in paths if path.startswith("/var/log/pods/kube-system_")]
    return [path for path in paths if path not in system], system


async def _pod_logs(vm: Machine) -> str:
    """A test's own pods, and only then the control plane.

    Not every pod log under one 400-line budget, which the control plane
    wins every time: etcd narrates each slow read and kube-apiserver each
    synced cache, so on a UML guest the two of them
    produce more than the budget by themselves.  Measured -- a failing
    nixkube DaemonSet whose init container was the whole question, and
    whose log did not appear in the report at all.

    kube-system is still worth having, so it gets a budget of its own.
    """
    found = (await vm.execute("find /var/log/pods -name '*.log'")).stdout.splitlines()
    parts = []
    for paths, each, budget in zip(by_owner(sorted(found)), (40, 15), (300, 150), strict=True):
        if paths:
            logs = await vm.execute(f"tail -n {each} -v {shlex.join(paths)} 2>&1")
            parts.append(tail(logs.stdout, budget))
    return "\n\n".join(parts)


async def diagnose(vm: Machine) -> str:
    """Everything worth knowing about a node that would not come up.

    A CI round trip on a cluster test is the better part of an hour, so a
    failure should answer the next question as well as the first one.
    kubelet says why it will not start; containerd says why a container
    would not; crictl says which ones exist; and the pod logs are where
    the control plane itself complains -- kubeadm's own output shows none
    of that, because from where it stands the apiserver simply never
    answered.
    """
    # containerd or crio: the unit `services.vivarium-k8s.cri` put behind the target.
    runtime = (
        await vm.execute("systemctl show --property Requires --value vivarium-k8s-cri.target")
    ).stdout.split() or ["containerd.service"]
    return (
        f"--- [{vm.name}] addresses and routes ---\n"
        f"{(await vm.execute('{ ip -brief addr; ip route; ip -6 route; } 2>&1')).stdout}\n"
        f"--- [{vm.name}] events, and the pods that are not running ---\n"
        f"{await unscheduled(vm)}\n"
        f"--- [{vm.name}] crictl ps -a ---\n{(await vm.execute('crictl ps -a 2>&1')).stdout}\n"
        f"--- [{vm.name}] kubelet ---\n{await vm.journal('kubelet.service', lines=80)}\n"
        f"--- [{vm.name}] {runtime[0]} ---\n{await vm.journal(runtime[0], lines=40)}\n"
        f"--- [{vm.name}] pod logs ---\n{await _pod_logs(vm)}"
    )
