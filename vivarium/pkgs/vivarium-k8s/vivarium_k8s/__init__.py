"""Bring a kubeadm cluster up on guests, and ask it questions.

A node knows nothing about the others -- see ``modules/k8s.nix`` -- so
everything needing the whole cluster in view lives here rather than in a
module: who joins whom, which /24 each node was given, the routes between
them, and whether anything is Ready.

This is a library and not a test.  ``tests/k8s.py`` is the three-node case,
and a phase outside this repository can build its own:

    from vivarium_runner import Machines
    from vivarium_k8s import apply_all, bring_up, cluster, wait_for_pods

    async def test(vms: Machines) -> None:
        cp = await bring_up(vms)
        api = await cluster(vms)
        await apply_all(api, Path("/nix/store/...").read_text())
        await wait_for_pods(api, cp, "app=web", namespace="default")

The API server is asked from the host, through kr8s (`cluster`). The
control plane's Machine goes with it for what a wait says and for the
report a failed one makes.

`vivarium.recipes.kubernetes` puts this package in the run's venv and
writes the nodes to the run's settings, where `bring_up` reads them.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypedDict, cast

import anyio
import kr8s
import kr8s.asyncio
import yaml
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from kr8s.asyncio.objects import DaemonSet, Deployment, Node, Secret
from vivarium_runner import guestdir
from vivarium_runner.machine import Machine, MachineError
from vivarium_runner.machines import Issuer, Machines

from .api import (
    CALL_TIMEOUT as CALL_TIMEOUT,
    FIELD_MANAGER as FIELD_MANAGER,
    Manifest as Manifest,
    apply as apply,
    apply_all as apply_all,
    as_object as as_object,
    condition as condition,
    connect as connect,
    delete as delete,
    drain as drain,
    find as find,
    listed as listed,
    logs as logs,
    manifests as manifests,
    pod_ready as pod_ready,
    pod_state as pod_state,
    pod_summary as pod_summary,
    raw as raw,
    retry as retry,
    run_in as run_in,
    status_code as status_code,
    wait_for_condition as wait_for_condition,
    wait_for_pod as wait_for_pod,
    wait_for_pods as wait_for_pods,
    wait_rolled_out as wait_rolled_out,
)
from .images import ImageError as ImageError, already_held, held_images, image_ids, latest, listed_as, store_path
from .waits import (
    INIT_TIMEOUT as INIT_TIMEOUT,
    JOIN_TIMEOUT as JOIN_TIMEOUT,
    POLL as POLL,
    READY_TIMEOUT as READY_TIMEOUT,
    UNIT_TIMEOUT as UNIT_TIMEOUT,
    diagnose as diagnose,
    unanswered as unanswered,
    until as until,
)


class NodeFacts(TypedDict):
    """One node's `services.vivarium-k8s`, as `vivarium.recipes.kubernetes`
    writes it to `settings.kubernetes.nodes`."""

    cni: str
    images: str
    skipAddons: list[str]  # noqa: N815 -- Nix writes it, so Nix spells it
    role: str
    persist: bool
    cluster: str


CONTROL_PLANE = "control-plane"
"""`services.vivarium-k8s.role` of a control plane."""

DEFAULT_CLUSTER = "kubernetes"
"""`services.vivarium-k8s.cluster` when a test sets none: kubeadm's own name."""


def cluster_of(facts: NodeFacts) -> str:
    # A spec from a vivarium without the option has no key.
    return facts.get("cluster", DEFAULT_CLUSTER)


def nodes(vms: Machines, cluster: str | None = None) -> dict[str, NodeFacts]:
    """The run's Kubernetes nodes, by name: every cluster's, or *cluster*'s.

    The recipe lists every guest with `services.vivarium-k8s.enable`, so a
    cache guest, for one, is not here.
    """
    found = cast(dict[str, NodeFacts], vms.settings.get("kubernetes", {}).get("nodes", {}))
    if not found:
        raise MachineError(
            "this run has no Kubernetes node: set vivarium.recipes.kubernetes.enable"
            " in mkTest and services.vivarium-k8s.enable on a guest"
        )
    if cluster is None:
        return found
    members = {name: facts for name, facts in found.items() if cluster_of(facts) == cluster}
    if not members:
        raise MachineError(f"no node of the cluster {cluster!r}; the run has the clusters {sorted(clusters(vms))}")
    return members


def clusters(vms: Machines) -> list[str]:
    """The names of the run's clusters (`services.vivarium-k8s.cluster`)."""
    return sorted({cluster_of(facts) for facts in nodes(vms).values()})


def _which_cluster(vms: Machines, cluster: str | None, node: str | None = None) -> str:
    """*cluster*, else the cluster of *node*, else the run's one cluster."""
    if cluster is not None:
        return cluster
    every = nodes(vms)
    if node is not None and node in every:
        return cluster_of(every[node])
    names = clusters(vms)
    if len(names) != 1:
        raise MachineError(f"this run has the clusters {names}: name one with `cluster=`")
    return names[0]


# The taint kubeadm puts on a control plane so that nothing schedules there.
CONTROL_PLANE_TAINT = "node-role.kubernetes.io/control-plane"

UPLINK_LABEL = "vivarium.dev/uplink-address"
"""A node's address behind the router, which the router's LoadBalancer
controller routes to: `uplinkLabel` in modules/k8s.nix, `UPLINK_LABEL` in vivarium_lb."""

# The two addon pods, as label selectors, for `bring_up`'s `addons`.
#
# **kube-proxy is not optional in the way it looks.** It makes ClusterIP
# Services reachable, and the cluster has one whether or not a test declares
# any: `kubernetes.default`, at the first address of the service subnet, is
# how everything inside a pod reaches the API server. Take kube-proxy away
# and nothing gets DNAT'd there, so any in-cluster client -- kubectl in a
# Job, a controller using its ServiceAccount -- fails to reach the apiserver
# at all. Measured: nixkube's init Job runs `kubectl get secret` and exits
# non-zero without it.
#
# CoreDNS genuinely is optional. In-cluster clients read
# KUBERNETES_SERVICE_HOST, which is an address rather than a name, so nothing
# resolves anything unless a test asks it to. Skipping it saves two pods on a
# one-CPU guest and a great deal of log noise, because a sandboxed CoreDNS
# spends its life timing out against an upstream resolver it cannot reach.
# What a node writes when it declares PersistentVolumes -- see
# `services.vivarium-k8s.persistentVolumes` and `provision_storage`.
STORAGE_MANIFEST = "/etc/vivarium-k8s/storage.yaml"
# `services.vivarium-k8s.runtimes` and `provision_runtimes`.
RUNTIME_MANIFEST = "/etc/vivarium-k8s/runtimes.yaml"
KUBEADM_CONFIG = "/etc/vivarium-k8s/kubeadm-config.yaml"

KUBE_PROXY = "k8s-app=kube-proxy"
KUBE_DNS = "k8s-app=kube-dns"

DEFAULT_ADDONS = (KUBE_PROXY, KUBE_DNS)


async def kubectl(vm: Machine, args: str, timeout: float = 120) -> str:
    """Run the node's own kubectl; returns its stdout. For a request whose
    way from the guest is the subject. Any other goes through `cluster`."""
    return (await vm.succeed(f"kubectl {args}", timeout=timeout)).stdout


async def wait_for_images(vms: Mapping[str, Machine]) -> None:
    """No node is any use to kubeadm until containerd has the images.

    `UNIT_TIMEOUT` and not a number of its own.  This unit reads tarballs
    off the host store and hands them to containerd, so it is bounded by
    a local disk and nothing else -- if it has not finished in five
    minutes it is not importing slowly, it is stuck.
    """
    async with anyio.create_task_group() as group:
        for vm in vms.values():
            group.start_soon(vm.units.wait, "k8s-load-images.service", UNIT_TIMEOUT)


# Where kubeadm's own narration lands, so that a deadline does not throw it
# away.
#
# `execute` returns the output when the command returns, and a command that
# is killed at `timeout` returns nothing at all -- which is how a GHA run of
# this test failed with "timed out after 300 seconds" and not one word about
# which phase kubeadm was in.  A file on the node survives the kill.
INIT_LOG = "/tmp/kubeadm-init.log"


async def init_control_plane(cp: Machine) -> None:
    """`kubeadm init` on *cp*."""
    cp.say("[k8s] cp: kubeadm init ...")
    # Redirected and then printed, rather than piped through `tee`: a pipe
    # would report tee's exit status, and /bin/sh here has no `pipefail`.
    command = f"kubeadm init --config {KUBEADM_CONFIG} --v=2 > {INIT_LOG} 2>&1; rc=$?; cat {INIT_LOG}; exit $rc"
    try:
        done = await cp.execute(command, timeout=INIT_TIMEOUT, label="kubeadm init")
    except Exception as err:
        raise MachineError(
            f"[cp] kubeadm init did not finish in {INIT_TIMEOUT}s: {err}\n"
            + (await cp.succeed(f"tail -n 60 {INIT_LOG} 2>&1 || true")).stdout
            + "\n"
            + await diagnose(cp)
        ) from err
    if done.returncode != 0:
        raise MachineError(f"[cp] kubeadm init failed (exit {done.returncode}):\n{done.stdout}\n" + await diagnose(cp))
    cp.say("[k8s] cp: control plane is up")


# kube-proxy's store mount, as a server-side apply of these fields alone.
#
# Every image on these nodes is symlinks into /nix/store, so every
# container built from one needs the store to resolve them.  kubeadm's
# `patches.directory` covers the four static pods and CoreDNS; kube-proxy is
# applied from a manifest baked into kubeadm and has no patch target at all,
# so it is patched here, once, right after init.
#
# Doing it this way rather than through containerd's `base_runtime_spec`,
# which would give *every* container the store in three lines: a node that
# hands the store to pods that never asked for it cannot be used to test
# anything that puts /nix into a pod.  It would pass with its subject
# switched off.
KUBE_PROXY_STORE: Manifest = {
    "apiVersion": "apps/v1",
    "kind": "DaemonSet",
    "metadata": {"name": "kube-proxy", "namespace": "kube-system"},
    "spec": {
        "template": {
            "spec": {
                "containers": [
                    {
                        "name": "kube-proxy",
                        "volumeMounts": [{"name": "nix-store", "mountPath": "/nix/store", "readOnly": True}],
                    }
                ],
                "volumes": [{"name": "nix-store", "hostPath": {"path": "/nix/store", "type": "Directory"}}],
            }
        }
    },
}


async def patch_kube_proxy(api: kr8s.asyncio.Api, cp: Machine) -> None:
    """Give kube-proxy the store, since kubeadm will not."""

    # Asked for first: an apply to a DaemonSet that is not there would
    # try to create one of these few fields, and say so instead.
    async def installed() -> DaemonSet:
        found = await find(DaemonSet, "kube-proxy", api, namespace="kube-system")
        if found is None:
            raise MachineError(f"[{cp.name}] kubeadm installed no kube-proxy DaemonSet to give the store")
        return found

    await retry("the kube-proxy DaemonSet", installed, cp)
    await retry("kube-proxy to take the store", lambda: apply(api, KUBE_PROXY_STORE), cp)
    cp.say("[k8s] cp: kube-proxy has the store")


def ca_hash(certificate: bytes) -> str:
    """What `kubeadm join` pins a cluster's CA by: the digest of its public key."""
    key = x509.load_pem_x509_certificate(certificate).public_key()
    return "sha256:" + hashlib.sha256(key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).hexdigest()


TOKEN_LIFE = timedelta(hours=2)
"""As long as kubeadm keeps the certificates `upload-certs` uploads."""


def bootstrap_token(now: datetime) -> tuple[str, Manifest]:
    """A new token a node joins with, and the Secret that makes it one:
    what `kubeadm token create` makes."""
    token_id, secret = secrets.token_hex(3), secrets.token_hex(8)
    return f"{token_id}.{secret}", {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "bootstrap.kubernetes.io/token",
        "metadata": {"name": f"bootstrap-token-{token_id}", "namespace": "kube-system"},
        "stringData": {
            "token-id": token_id,
            "token-secret": secret,
            "expiration": (now + TOKEN_LIFE).isoformat(timespec="seconds"),
            "usage-bootstrap-authentication": "true",
            "usage-bootstrap-signing": "true",
            "auth-extra-groups": "system:bootstrappers:kubeadm:default-node-token",
        },
    }


async def join(
    api: kr8s.asyncio.Api,
    cp: Machine,
    workers: Sequence[Machine],
    control_planes: Sequence[Machine] = (),
    *,
    node_ip: bool = False,
) -> None:
    """Bring the workers and *control_planes* in with a token minted for this run.

    `vivarium-k8s-join` wraps the token, the endpoint and the CA's hash in
    a configuration carrying this cluster's timeouts, where the command
    line kubeadm prints would get kubeadm's defaults.

    A control plane joins with the key of certificates uploaded now, as
    the token is minted now: kubeadm deletes them after two hours. They
    join one at a time, since each adds an etcd member, and before the
    workers.

    *node_ip* gives each worker kubelet's `--node-ip` from its `ip`: a
    template's instance, whose address Nix does not know. Behind the
    router it also gets the label `UPLINK_LABEL`, which every other node
    has from Nix.
    """
    if not workers and not control_planes:
        return
    # The control plane endpoint, or the control plane's own address.
    endpoint = (await _admin_config(cp))["clusters"][0]["cluster"]["server"].removeprefix("https://")
    # Pins the cluster CA, so a worker cannot be talked into
    # bootstrapping against something else answering on that address.
    digest = ca_hash(await cp.files.read_bytes(CA_CERTIFICATE))
    token, secret = bootstrap_token(datetime.now(UTC))
    await retry("a token to join with", lambda: apply(api, secret), cp)
    key = ""
    if control_planes:
        # kubeadm makes the key: it refuses `--certificate-key` beside `--config`.
        upload = f"kubeadm init phase upload-certs --upload-certs --config {KUBEADM_CONFIG}"
        uploaded = (await cp.succeed(upload)).stdout
        key = uploaded.split()[-1] if uploaded.split() else ""
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise MachineError(f"[{cp.name}] could not read a certificate key out of:\n{uploaded}")

    async def one(worker: Machine, certificate_key: str = "") -> None:
        worker.say(f"[k8s] {worker.name}: kubeadm join ...")
        # Kept on the node for the same reason as `INIT_LOG`.
        log = "/tmp/kubeadm-join.log"
        flags = ""
        if node_ip:
            if worker.ip is None:
                raise MachineError(f"[{worker.name}] has no address on the lan to register with")
            flags = f"--node-ip {worker.ip} "
            if worker.spec.uplink_address is not None:
                flags += f"--node-labels {UPLINK_LABEL}={worker.spec.uplink_address} "
        try:
            done = await worker.execute(
                f"vivarium-k8s-join {flags}{endpoint} {token} {digest} {certificate_key}"
                f" > {log} 2>&1; rc=$?; cat {log}; exit $rc",
                timeout=JOIN_TIMEOUT,
                label="kubeadm join",
            )
        except Exception as err:
            raise MachineError(
                f"[{worker.name}] kubeadm join did not finish in"
                f" {JOIN_TIMEOUT}s: {err}\n"
                + (await worker.succeed(f"tail -n 60 {log} 2>&1 || true")).stdout
                + "\n"
                + await diagnose(worker)
            ) from err
        if done.returncode != 0:
            raise MachineError(
                f"[{worker.name}] kubeadm join failed (exit {done.returncode}):\n{done.stdout}\n"
                + await diagnose(worker)
            )
        worker.say(f"[k8s] {worker.name}: joined")

    for control_plane in control_planes:
        await one(control_plane, key)
    async with anyio.create_task_group() as group:
        for worker in workers:
            group.start_soon(one, worker, "")


async def _node_cidrs(api: kr8s.asyncio.Api) -> dict[str, str | None]:
    """Every Node, with the podCIDR it was given, if it was."""
    return {node.name: raw(node)["spec"].get("podCIDR") for node in await listed(Node, api)}


async def wire_pod_network(api: kr8s.asyncio.Api, cp: Machine, vms: Mapping[str, Machine]) -> None:
    """Give each node its CNI config, and a route to everyone else's pods.

    kube-controller-manager hands out a /24 per node, but nothing sets up
    a data path: this is the whole CNI, and it is about as small as one
    gets away with.  A real cluster would run an overlay here; guests on
    one Ethernet segment can just route.  A single node needs no routes
    at all and still needs the CNI configuration, or kubelet stays
    NotReady with "cni plugin not initialized".
    """
    # `kubeadm join` returns once the node has registered, which is not
    # the same instant kube-controller-manager's IPAM has given it a
    # /24: reading the node list straight afterwards is a race that a
    # fast join loses.
    cidrs: dict[str, str | None] = {}

    async def assigned() -> tuple[bool, str]:
        cidrs.clear()
        cidrs.update(await _node_cidrs(api))
        missing = sorted(name for name, cidr in cidrs.items() if not cidr)
        return not missing and len(cidrs) == len(vms), (
            f"without a podCIDR: {', '.join(missing) or 'none'}; nodes: {', '.join(sorted(cidrs)) or 'none'}"
        )

    await until("every node to be given a podCIDR", assigned, JOIN_TIMEOUT, cp)
    cp.say(f"[k8s] pod subnets: {cidrs}")

    if set(cidrs) != set(vms):
        raise MachineError(f"[cp] the cluster has {sorted(cidrs)}, the test booted {sorted(vms)}")

    async with anyio.create_task_group() as group:
        for vm in vms.values():
            group.start_soon(_wire, vm, [peer for peer in vms.values() if peer is not vm], cidrs)


async def _wire(vm: Machine, peers: Sequence[Machine], cidrs: Mapping[str, str | None]) -> None:
    """*vm*'s CNI configuration, and its route to each of *peers*' pods."""
    await vm.succeed(f"vivarium-k8s-cni {cidrs[vm.name]}")
    for peer in peers:
        await _route(vm, peer, cidrs[peer.name])


async def wait_for_ready_nodes(api: kr8s.asyncio.Api, cp: Machine, expected: int) -> None:
    async def check() -> tuple[bool, str]:
        found = {node.name: condition(raw(node), "Ready") for node in await listed(Node, api)}
        said = ", ".join(f"{name}={'Ready' if ready else 'NotReady'}" for name, ready in sorted(found.items()))
        return sum(found.values()) == expected, said or "no nodes"

    await until(f"{expected} Ready nodes", check, READY_TIMEOUT, cp)
    cp.say(f"[k8s] all {expected} nodes Ready")


async def wait_for_dns(vm: Machine, host: str = "registry.k8s.io", timeout: float = 120) -> None:
    """A node that pulls its images has to resolve a name first.

    kubeadm asks containerd for an image within seconds of the guest
    reaching multi-user, and the guest's resolver is configured from DHCP
    by systemd-resolved at about the same moment.  Lose that race and the
    first thing that happens is `failed to pull and unpack image
    "registry.k8s.io/etcd:3.6.8-0": ... lookup registry.k8s.io: no such
    host`, which reads as a broken registry rather than as a resolver
    that was not ready.  Measured on a GitHub runner, five seconds after
    boot; this host is slower to start the test and never lost it.

    **The evidence is vec0's address, not the resolver.**  The resolver
    is a constant now -- see `networking.nameservers` in
    modules/guest.nix -- so it is the same on a guest that resolves and
    on one that does not, and says nothing.  What differs is whether
    vec0 ever got its address: a guest with only a link-local address
    on vec0 has no route to any resolver, however good the address.
    That was the whole of it on a GitHub runner, under a report that
    named the resolver -- run 34943651620.

    Not `/etc/resolv.conf` either: on a systemd-resolved guest that file
    is the 127.0.0.53 stub whatever happens.
    """

    async def check() -> tuple[bool, str]:
        if found := await vm.net.lookup(host):
            return True, " ".join(found)
        uplink = ", ".join(one["address"] for one in await vm.net.addresses("vec0", family=4))
        return False, f"not yet, and vec0 has {uplink or '(no IPv4 address)'}"

    await until(f"{vm.name} to resolve {host}", check, timeout, vm)


async def untaint(api: kr8s.asyncio.Api, cp: Machine) -> None:
    """Let workloads run on the control plane.

    kubeadm taints it so that nothing schedules there, which is right for a
    cluster with workers and leaves a single-node cluster unable to run
    anything at all.
    """

    async def removed() -> None:
        node = await Node.get(cp.name, api=api)
        with contextlib.suppress(kr8s.TaintNotFoundError):  # A kept cluster is untainted already.
            await node.taint(CONTROL_PLANE_TAINT, effect="-")

    await retry(f"the taints of {cp.name}", removed, cp)
    cp.say("[k8s] control plane will schedule workloads")


async def taint(api: kr8s.asyncio.Api, cp: Machine) -> None:
    """Keep workloads off the control plane, as kubeadm does: for a kept
    cluster that an earlier run made schedulable."""

    async def added() -> bool:
        node = await Node.get(cp.name, api=api)
        try:
            await node.taint(CONTROL_PLANE_TAINT, effect="NoSchedule")
        except ValueError:  # It has the taint.
            return False
        return True

    if await retry(f"the taints of {cp.name}", added, cp):
        cp.say("[k8s] control plane is tainted again")


async def provision_storage(api: kr8s.asyncio.Api, vms: Mapping[str, Machine]) -> None:
    """Apply the PersistentVolumes every node declares, if any does.

    A node writes ``STORAGE_MANIFEST`` when
    ``services.vivarium-k8s.persistentVolumes`` is above zero, and nothing when
    it is not -- so this asks the guests rather than taking an argument,
    and a test that wants storage says so in one place.

    Each node's file names volumes pinned to that node, so the file is
    read where it was written.  Applying the same StorageClass once per
    node is deliberate and costs nothing: an apply is idempotent.
    """
    for name in await _apply_node_manifests(api, vms, STORAGE_MANIFEST):
        vms[name].say(f"[k8s] {name} offers storage")


async def provision_runtimes(api: kr8s.asyncio.Api, vms: Mapping[str, Machine]) -> None:
    """Apply the RuntimeClasses every node declares, if any does.

    ``services.vivarium-k8s.runtimes`` writes ``RUNTIME_MANIFEST``, on the same
    terms as ``provision_storage``.
    """
    for name in await _apply_node_manifests(api, vms, RUNTIME_MANIFEST):
        vms[name].say(f"[k8s] {name} offers runtime classes")


async def _apply_node_manifests(api: kr8s.asyncio.Api, vms: Mapping[str, Machine], path: str) -> list[str]:
    """Apply *path* from every node that has it; return those nodes' names."""
    applied: list[str] = []
    for name, vm in vms.items():
        if not await vm.files.exists(path):
            continue
        text = await vm.files.read_text(path)
        await retry(f"{path} of {name}", lambda text=text: apply_all(api, text), vm)
        applied.append(name)
    return applied


STATE_KEY = "vivarium_k8s"
"""This package's entry in `vms.state`: `{"kubeadm": <sha256 of the
control plane's KUBEADM_CONFIG>}`, written once `kubeadm init` succeeds.
A cluster other than `DEFAULT_CLUSTER` keeps its own key, `kubeadm:<name>`."""


def _state_key(cluster: str) -> str:
    return "kubeadm" if cluster == DEFAULT_CLUSTER else f"kubeadm:{cluster}"


ADMIN_CONF = "/etc/kubernetes/admin.conf"
CA_CERTIFICATE = "/etc/kubernetes/pki/ca.crt"
KUBELET_CONF = "/etc/kubernetes/kubelet.conf"


async def _fingerprint(cp: Machine) -> str:
    return hashlib.sha256(await cp.files.read_bytes(KUBEADM_CONFIG)).hexdigest()


async def kept_cluster(
    cp: Machine, workers: Sequence[Machine], vms: Machines, cluster: str = DEFAULT_CLUSTER
) -> list[Machine] | None:
    """The workers to join into the cluster *cp* kept, or `None` when *cp*
    kept none and the cluster starts blank.

    A node keeps kubeadm's state only with `services.vivarium-k8s.persist`,
    in a named environment. The fingerprint is the kubeadm configuration
    the cluster was made from: kubeadm reads it at `init` and nowhere else,
    so a kept cluster with another one would ignore this run's.
    """
    fingerprint = await _fingerprint(cp)
    joined = {vm.name for vm in workers if await vm.files.exists(KUBELET_CONF)}
    if not await cp.files.exists(ADMIN_CONF):
        if joined:
            raise MachineError(
                f"{sorted(joined)} kept a cluster that the control plane {cp.name} did not;"
                " remove the environment with `vivarium rm` and bring it up again"
            )
        vms.state.get(STATE_KEY, {}).pop(_state_key(cluster), None)
        return None
    recorded = vms.state.get(STATE_KEY, {}).get(_state_key(cluster))
    if recorded != fingerprint:
        why = (
            "an earlier `kubeadm init` did not finish"
            if recorded is None
            else "it was made from another kubeadm configuration, and kubeadm reads that only at init"
        )
        raise MachineError(
            f"[{cp.name}] the kept cluster does not fit this run: {why}."
            " Remove the environment with `vivarium rm` and bring it up again"
        )
    cp.say(f"[k8s] {cp.name}: resumes the kept cluster")
    return [vm for vm in workers if vm.name not in joined]


async def wait_for_api(vms: Machines, cp: Machine, cluster_name: str) -> kr8s.asyncio.Api:
    """A kept control plane starts its static pods at boot; wait until the
    API server is ready, and return its API."""

    async def ready() -> tuple[bool, kr8s.asyncio.Api | str]:
        api = await cluster(vms, cluster_name)
        async with api.call_api("GET", version="", base="/readyz", raise_for_status=False) as response:
            if not response.is_success:
                return False, response.text
        return True, api

    # `until` returns the evidence of the check that passed: the API.
    return cast(kr8s.asyncio.Api, await until("the kept API server", ready, INIT_TIMEOUT, cp))


async def bring_up(
    vms: Machines,
    cp_name: str = "cp",
    schedulable: bool | None = None,
    addons: Sequence[str] = DEFAULT_ADDONS,
    cluster: str | None = None,
) -> Machine:
    """The whole sequence, from booted guests to a cluster that works.

    Returns the control plane machine.

    *cluster* is the ``services.vivarium-k8s.cluster`` to bring up. The
    default is the cluster of *cp_name*, or the run's one cluster. A run
    with several brings each up with its own call; phases whose ``nodes``
    are different clusters bring them up at the same time.

    ``services.vivarium-k8s.images`` decides how the nodes start, and must be
    the same on every node.  Under ``"nix"`` the node imports every image at
    boot and each one is symlinks into ``/nix/store``, so this waits for that
    import and gives kube-proxy the store.  Under ``"pull"`` there is no
    import to wait for -- waiting would hang until the deadline on a unit
    nobody created -- and nothing needs patching.  It waits for a name to
    resolve instead, which is the thing a pulling node cannot start
    without.  See :func:`wait_for_dns`.

    *schedulable* removes the control planes' taint.  The default decides by
    size: a cluster of control planes has nowhere else to put a pod, and
    one with workers should keep the control planes for the control plane.

    *cp_name* runs ``kubeadm init``, or the first control plane by name when
    no control plane has that name; the others join it with
    ``--control-plane``, behind the endpoint the run's router balances
    (``vivarium.recipes.kubernetes``, nixidae/nixidae#1592).

    *addons* are the addon pods to wait for, as label selectors.  Pass ``()``
    for a cluster that runs neither -- see ``DEFAULT_ADDONS``.  It has to
    agree with ``services.vivarium-k8s.skipAddons``, which decides what kubeadm
    installs in the first place: waiting for a pod nobody created hangs
    until the deadline, and not waiting for one that exists lets a test
    start before cluster DNS answers.

    The nodes are what ``vivarium.recipes.kubernetes`` wrote to
    ``vms.settings``: every guest with ``services.vivarium-k8s`` enabled. The
    rest of the run, a cache guest for one, is left alone.

    A cluster kept with ``services.vivarium-k8s.persist`` skips ``kubeadm
    init`` and the kube-proxy patch, and joins only a worker that kept
    nothing, in place of its old Node: see ``kept_cluster``. It deletes a
    Node that no guest of this run is. The rest runs
    again and leaves what is already done, since the guests' roots, the
    host's forwards and the router start blank each run.

    Nodes with ``services.vivarium-k8s.cni = "external"`` get no pod network
    from here: the test deploys its own CNI. Until it does, no node is
    Ready and no pod-network pod runs, CoreDNS included, so this returns
    without waiting for either; host-network addons such as kube-proxy are
    still waited for.
    """
    which = _which_cluster(vms, cluster, cp_name)
    facts = nodes(vms, which)
    absent = sorted(set(facts) - set(vms))
    if absent:
        raise MachineError(f"this phase does not hold the nodes {absent}; add them to its `nodes`")
    guests = {name: vms[name] for name in facts}
    cnis = {node["cni"] for node in facts.values()}
    external = cnis == {"external"}
    if not external and "external" in cnis:
        raise MachineError("services.vivarium-k8s.cni differs between nodes; one cluster has one CNI")
    sources = {node["images"] for node in facts.values()}
    if len(sources) != 1:
        raise MachineError(f"services.vivarium-k8s.images differs between nodes ({sorted(sources)}); set one for all")
    control_planes = sorted(name for name, node in facts.items() if node["role"] == CONTROL_PLANE)
    if not control_planes:
        raise MachineError("this run has no control plane: set services.vivarium-k8s.role on a node")
    # Each control plane keeps etcd, or none: one that kept nothing would
    # join again beside its own old etcd member.
    if len({facts[name]["persist"] for name in control_planes}) != 1:
        raise MachineError(f"services.vivarium-k8s.persist differs between the control planes {control_planes}")
    first = cp_name if cp_name in control_planes else control_planes[0]
    cp = guests[first]
    others = [guests[name] for name in control_planes if name != first]
    workers = [vm for name, vm in guests.items() if name not in control_planes]
    if schedulable is None:
        schedulable = not workers

    for vm in guests.values():
        await vm.units.wait("vivarium-k8s-cri.target", timeout=UNIT_TIMEOUT)
    if sources == {"nix"}:
        await wait_for_images(guests)
    else:
        for vm in guests.values():
            await wait_for_dns(vm)

    # Several control planes sit behind the router, which balances them.
    balancer = vms.settings.get("kubernetes", {}).get("api", {}).get("router")
    door = None if balancer is None else vms[balancer]
    joining = await kept_cluster(cp, others + workers, vms, which)
    if joining is None:
        await init_control_plane(cp)
        vms.state.setdefault(STATE_KEY, {})[_state_key(which)] = await _fingerprint(cp)
        await host_kubeconfig(cp, vms, through=door, cluster=which)
        api = await retry("the API server", lambda: connect(kubeconfig_path(vms, which)), cp)
        # Every image on the node is symlinks into the store. A skipped
        # kube-proxy has no DaemonSet to give it to.
        if sources == {"nix"} and "kube-proxy" not in facts[first]["skipAddons"]:
            await patch_kube_proxy(api, cp)
        joining = others + workers
    else:
        await host_kubeconfig(cp, vms, through=door, cluster=which)
        api = await wait_for_api(vms, cp, which)
        # A worker that kept nothing left its Node behind, maybe still
        # Ready: kubeadm refuses to join a second Node of that name. A
        # Node no guest is (a worker gone from the test, an instance a
        # live run added) would hold a podCIDR nothing routes.
        known = {node.name for node in await retry("the Nodes", lambda: listed(Node, api), cp)}
        stale = sorted(known & {vm.name for vm in joining} | (known - set(guests)))
        for name in stale:
            await delete(Node(name, api=api), cp)
        if stale:
            cp.say(f"[k8s] {cp.name}: deleted the Nodes {stale}")
    await join(api, cp, [vm for vm in joining if vm in workers], [vm for vm in joining if vm in others])
    if not external:
        await wire_pod_network(api, cp, guests)
        await wait_for_ready_nodes(api, cp, len(guests))
    await provision_storage(api, guests)
    await provision_runtimes(api, guests)
    for selector in addons:
        if external and selector == KUBE_DNS:
            continue
        await wait_for_pods(api, cp, selector)

    # Every run, both ways: a kept cluster keeps whatever its last run left.
    for name in control_planes:
        await (untaint if schedulable else taint)(api, guests[name])

    router = vms.settings.get("kubernetes", {}).get("loadBalancer", {}).get("router")
    if router is not None:
        await connect_load_balancer(api, cp, vms[router])
    cert_manager = vms.settings.get("kubernetes", {}).get("certManager")
    if cert_manager is not None:
        if vms.trust is None:
            raise MachineError("certManager needs the run's lab CA, and this session has none")
        await install_cert_manager(api, cp, cert_manager["manifest"])
        await connect_issuer(api, cp, await vms.trust.issuer(), cert_manager["issuer"])
    return cp


ADDING = anyio.Lock()
"""One `add_node` or `remove_node` at a time: each reads the cluster's
Nodes, and two at once would each wire the other in half."""


def templates(vms: Machines) -> dict[str, NodeFacts]:
    """The run's templates that make a Kubernetes node, by name: what `add_node` launches."""
    return cast(dict[str, NodeFacts], vms.settings.get("kubernetes", {}).get("templates", {}))


def _control_plane(vms: Machines, cluster: str) -> Machine:
    """A control plane of *cluster* in this phase, to mint the join token and ask the API."""
    facts = nodes(vms, cluster)
    planes = sorted(name for name, node in facts.items() if node["role"] == CONTROL_PLANE and name in vms)
    if not planes:
        raise MachineError(
            f"adding a node needs a control plane of {cluster!r} in this phase; the phase has {sorted(vms)}"
        )
    return vms[planes[0]]


async def _members(api: kr8s.asyncio.Api, vms: Mapping[str, Machine]) -> dict[str, Machine]:
    """The guests the cluster has a Node for."""
    return {node.name: vms[node.name] for node in await listed(Node, api) if node.name in vms}


async def _pod_cidrs(api: kr8s.asyncio.Api, cp: Machine, name: str) -> dict[str, str | None]:
    """Every Node's podCIDR, once the Node *name* has one."""

    async def assigned() -> tuple[bool, dict[str, str | None]]:
        cidrs = await _node_cidrs(api)
        return bool(cidrs.get(name)), cidrs

    return await until(f"{name} to be given a podCIDR", assigned, JOIN_TIMEOUT, cp)


async def add_node(vms: Machines, template: str, name: str) -> Machine:
    """Launch *name* from *template* and join it to the running cluster as
    a worker; return it once its Node is Ready.

    *template* is one of :func:`templates`: a template with
    ``services.vivarium-k8s.enable``. The instance registers its address on
    the lan, which the runner gives it at launch, and every node routes to
    its pods. A resumed environment deletes its Node, since no guest is it
    then (:func:`bring_up`).
    """
    facts = templates(vms)
    if template not in facts:
        raise MachineError(f"no Kubernetes template {template!r}; the run has {sorted(facts)}")
    if facts[template]["role"] != "worker":
        raise MachineError(
            f"template {template!r} is a {facts[template]['role']}; a node added at run time is a worker"
        )
    which = cluster_of(facts[template])
    cp = _control_plane(vms, which)
    api = await cluster(vms, which)
    async with ADDING:
        vm = await vms.launch(template, name)
        await vm.units.wait("vivarium-k8s-cri.target", timeout=UNIT_TIMEOUT)
        if facts[template]["images"] == "nix":
            await wait_for_images({name: vm})
        else:
            await wait_for_dns(vm)
        await join(api, cp, [vm], node_ip=True)

        # kubelet registers the Node after `kubeadm join` returns: measured 0.4 s.
        async def registered() -> tuple[bool, str]:
            known = await _node_cidrs(api)
            return name in known, f"Nodes: {', '.join(sorted(known))}"

        await until(f"a Node {name}", registered, JOIN_TIMEOUT, cp)
        members = await _members(api, vms)
        if facts[template]["cni"] != "external":
            cidrs = await _pod_cidrs(api, cp, name)
            peers = [peer for peer in members.values() if peer is not vm]
            async with anyio.create_task_group() as group:
                group.start_soon(_wire, vm, peers, cidrs)
                for peer in peers:
                    group.start_soon(_route, peer, vm, cidrs[name])
            await wait_for_condition(Node(name, api=api), "Ready", cp)
        await provision_runtimes(api, {name: vm})
    vm.say(f"[k8s] {name}: added from {template}")
    return vm


async def _route(vm: Machine, peer: Machine, cidr: str | None) -> None:
    """*vm*'s route to *peer*'s pods."""
    if cidr is None or peer.ip is None:
        raise MachineError(f"[{vm.name}] no route to {peer.name}'s pods: its podCIDR is {cidr}, its address {peer.ip}")
    await vm.net.set_route(cidr, peer.ip, "vec1")


async def remove_node(vms: Machines, name: str, cluster_name: str | None = None) -> None:
    """Delete the Node of *name*, an instance :func:`add_node` launched, its
    routes on the other nodes, and the instance. *cluster_name* is the one it
    joined; the default is the run's one cluster."""
    which = _which_cluster(vms, cluster_name)
    cp = _control_plane(vms, which)
    api = await cluster(vms, which)
    async with ADDING:
        cidr = (await _node_cidrs(api)).get(name)
        await drain(api, cp, name)
        await delete(Node(name, api=api), cp)
        if cidr:
            for peer in (await _members(api, vms)).values():
                await peer.net.remove_route(cidr)
        await vms.terminate(name)
    cp.say(f"[k8s] {name}: removed")


LOADS = "load"
"""Where a host tarball waits in a node's `/artifacts` while it is imported."""

IMPORT_TIMEOUT = 10 * 60
"""Seconds one node has to import what `load_images` gives it."""


async def load_images(vms: Machines, tarballs: Sequence[str | Path], on: Sequence[str] = ()) -> dict[str, list[str]]:
    """Import *tarballs* into the container runtime of the nodes *on*, by
    default every node: ``docker save`` or OCI archives, gzipped or not, each
    image whole. Returns the images each node now has, by node. A node
    whose runtime holds every image of a tarball under the same ID skips
    that tarball.

    A tarball in the host's store reaches a node through its store view;
    one outside it is copied into the node's ``/artifacts`` and removed after
    the import. A pod that runs a loaded image asks for its tag with
    ``imagePullPolicy: IfNotPresent`` or ``Never``, as on kind. An image whose
    layers point into ``/nix/store`` (``includeStorePaths = false``) is no case
    for this: give it to ``services.vivarium-k8s.extraImages``.
    """
    targets = list(on) or list(nodes(vms))
    absent = sorted(set(targets) - set(vms))
    if absent:
        raise MachineError(f"no node {absent} in this run")
    sources = [Path(tarball).resolve() for tarball in tarballs]
    try:
        images = {source: await anyio.to_thread.run_sync(image_ids, source) for source in sources}
    except ImageError as error:
        raise MachineError(str(error)) from error
    refs = {source: sorted(found) for source, found in images.items()}
    wanted = sorted({ref for found in refs.values() for ref in found})
    loaded: dict[str, list[str]] = {}

    async def one(vm: Machine) -> None:
        staged: list[Path] = []
        inside: list[str] = []
        # A runtime that does not answer holds nothing: import everything.
        listing = await vm.execute("crictl images -o json", timeout=60)
        held = held_images(listing.stdout) if listing.returncode == 0 else {}
        todo = [source for source in sources if not already_held(images[source], held)]
        if not todo:
            vm.say(f"[k8s] {vm.name}: already holds {', '.join(source.name for source in sources)}")
            loaded[vm.name] = wanted
            return
        try:
            for source in todo:
                kept = store_path(source)
                if kept is not None:
                    await vm.add_paths([str(kept)])
                    inside.append(str(source))
                    continue
                artifacts = vms.artifacts / vm.name
                name = f"{LOADS}/{uuid.uuid4().hex[:8]}-{source.name}"
                staged.append(artifacts / name)
                await anyio.to_thread.run_sync(_stage, source, artifacts, name)
                inside.append(f"/artifacts/{name}")
            vm.say(f"[k8s] {vm.name}: importing {', '.join(source.name for source in todo)}")
            listed = await vm.succeed("vivarium-k8s-import " + shlex.join(inside), timeout=IMPORT_TIMEOUT)
        finally:
            for target in staged:
                target.unlink(missing_ok=True)
        present = set(listed.stdout.split()) | held.keys()
        missing = [ref for ref in wanted if not listed_as(ref) & present]
        if missing:
            raise MachineError(f"[{vm.name}] the runtime lists no {missing} after the import:\n{listed.stdout}")
        loaded[vm.name] = wanted

    async with anyio.create_task_group() as group:
        for name in targets:
            group.start_soon(one, vms[name])
    for ref in sorted({ref for found in refs.values() for ref in found}):
        if latest(ref):
            vms[targets[0]].say(
                f"[k8s] {ref} is `latest`: a pod needs imagePullPolicy IfNotPresent or Never to run it, or kubelet pulls"
            )
    return loaded


def _stage(source: Path, artifacts: Path, name: str) -> None:
    """A copy of *source* as *name* below a guest's *artifacts*.

    Not a hard link: the guest's root could then change *source* itself.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with source.open("rb") as tarball, os.fdopen(guestdir.open_file(artifacts, name, flags), "wb") as out:
        shutil.copyfileobj(tarball, out, 1 << 20)


APISERVER_PORT = 6443

APISERVER_NAME = "kubernetes"
"""A name kubeadm puts in every API server certificate. The host reaches
the server on a forward address, `127.0.0.N`, which the certificate does
not hold, so the kubeconfig checks this name instead."""


def kubeconfig_path(vms: Machines, cluster: str | None = None) -> Path:
    """Where `host_kubeconfig` writes *cluster*'s kubeconfig: `access/kubeconfig`
    in a run with one cluster, `access/<cluster>/kubeconfig` in a run with several."""
    if len(clusters(vms)) == 1:
        return vms.access / "kubeconfig"
    return vms.access / _which_cluster(vms, cluster) / "kubeconfig"


def _rename(config: dict[str, Any], cluster: str) -> None:
    """Name *config*'s user and context after *cluster*. kubeadm names every
    cluster's admin `kubernetes-admin`, so two files in one `KUBECONFIG`
    would share one user, and kubectl would take the first file's key."""
    user = f"{cluster}-admin"
    for entry in config["users"]:
        entry["name"] = user
    for entry in config["contexts"]:
        entry["name"] = cluster
        entry["context"]["user"] = user
    config["current-context"] = cluster


async def _admin_config(cp: Machine) -> Manifest:
    """*cp*'s admin kubeconfig, with its certificates and key in it."""
    return cast(Manifest, yaml.safe_load(await cp.files.read_text(ADMIN_CONF)))


async def cluster(vms: Machines, name: str | None = None, namespace: str = "default") -> kr8s.asyncio.Api:
    """The API of the cluster *name*, by default the run's one cluster, from
    the host. *namespace* is where an object that names none goes.

    :func:`bring_up` writes the kubeconfig this reads, so it runs first."""
    path = kubeconfig_path(vms, name)
    if not await anyio.Path(path).exists():
        raise MachineError(f"no kubeconfig at {path}: `bring_up` writes it, in this phase or an earlier one")
    return await connect(path, namespace)


async def host_kubeconfig(
    cp: Machine, vms: Machines, through: Machine | None = None, cluster: str | None = None
) -> Path:
    """*cp*'s admin kubeconfig at `kubeconfig_path`, aimed at the host's
    forward of the API server on *through*, *cp* itself by default: the
    router, for a cluster with several control planes. `modules/k8s.nix`
    forwards 6443 on a control plane; where the test's own
    `vivarium.inbound` does not, this opens a forward.

    In a run with several clusters, the context is the cluster's name and
    the exported `KUBECONFIG` lists every cluster's file written so far."""
    door = through or cp
    server = f"https://{(door.reachable(APISERVER_PORT) or await door.open_inbound(APISERVER_PORT))[0]}"
    config = await _admin_config(cp)
    for entry in config["clusters"]:
        entry["cluster"]["server"] = server
        entry["cluster"]["tls-server-name"] = APISERVER_NAME
    several = len(clusters(vms)) > 1
    which = _which_cluster(vms, cluster, cp.name)
    if several:
        _rename(config, which)
    path = kubeconfig_path(vms, which)
    await anyio.Path(path.parent).mkdir(parents=True, exist_ok=True)
    # Owner only: it holds the cluster admin's key.
    await anyio.Path(path).touch(mode=0o600)
    await anyio.Path(path).write_text(json.dumps(config, indent=2) + "\n")
    # Each call writes its file before it lists them, so the last of two
    # concurrent calls exports both.
    written = [kubeconfig_path(vms, name) for name in clusters(vms)] if several else [path]
    present = [str(each) for each in written if await anyio.Path(each).exists()]
    await vms.export("KUBECONFIG", os.pathsep.join(present))
    cp.say(f"[k8s] host kubeconfig: {path} (server {server})")
    return path


LOAD_BALANCER_RBAC = """
apiVersion: v1
kind: ServiceAccount
metadata: {name: vivarium-lb, namespace: kube-system}
---
apiVersion: v1
kind: Secret
type: kubernetes.io/service-account-token
metadata:
  name: vivarium-lb
  namespace: kube-system
  annotations: {kubernetes.io/service-account.name: vivarium-lb}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata: {name: vivarium-lb}
rules:
- apiGroups: [""]
  resources: [services, nodes]
  verbs: [get, list, watch]
- apiGroups: [""]
  resources: [services/status]
  verbs: [patch, update]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata: {name: vivarium-lb}
roleRef: {apiGroup: rbac.authorization.k8s.io, kind: ClusterRole, name: vivarium-lb}
subjects:
- {kind: ServiceAccount, name: vivarium-lb, namespace: kube-system}
"""

LOAD_BALANCER_CREDENTIALS = "/run/vivarium-lb/serviceaccount"
"""Where `modules/k8s-lb.nix` waits for them: the token's arrival starts
the controller."""


async def connect_load_balancer(api: kr8s.asyncio.Api, cp: Machine, router: Machine) -> None:
    """Give the router's LoadBalancer controller a ServiceAccount: what it
    may read and patch, nothing more. Its token, CA and namespace go to
    `LOAD_BALANCER_CREDENTIALS` on *router*, the token last."""
    await retry("the vivarium-lb ServiceAccount", lambda: apply_all(api, LOAD_BALANCER_RBAC), cp)

    async def issued() -> tuple[bool, dict[str, str]]:
        secret = await find(Secret, "vivarium-lb", api, namespace="kube-system")
        data: dict[str, str] = {} if secret is None else raw(secret).get("data", {})
        # The token is no evidence to print.
        return "token" in data, data if "token" in data else {"has": ", ".join(sorted(data))}

    data = await until("the vivarium-lb token", issued, READY_TIMEOUT, cp)
    for name in ("namespace", "ca.crt", "token"):
        value = base64.b64decode(data[name])
        await router.files.write_bytes(f"{LOAD_BALANCER_CREDENTIALS}/{name}", value, mode=0o600, parents=0o700)
    cp.say(f"[k8s] {router.name}: LoadBalancer controller credentials written")


CERT_MANAGER_NAMESPACE = "cert-manager"
CA_SECRET = "vivarium-ca"
"""The run's intermediate CA, in `CERT_MANAGER_NAMESPACE`: where
cert-manager reads a ClusterIssuer's secret."""


async def install_cert_manager(api: kr8s.asyncio.Api, cp: Machine, manifest: str) -> None:
    """Apply *manifest*, a file on the host, and wait until its webhook can
    admit an issuer."""
    text = await anyio.Path(manifest).read_text()
    await retry("cert-manager's manifest", lambda: apply_all(api, text), cp)

    async def available() -> tuple[bool, str]:
        found = {
            each.name: condition(raw(each), "Available")
            for each in await listed(Deployment, api, namespace=CERT_MANAGER_NAMESPACE)
        }
        return bool(found) and all(found.values()), str(found)

    await until("cert-manager's Deployments", available, READY_TIMEOUT, cp)
    cp.say("[k8s] cert-manager is available")


async def connect_issuer(api: kr8s.asyncio.Api, cp: Machine, issuer: Issuer, name: str) -> None:
    """A ClusterIssuer *name* that signs with *issuer*.

    The Secret's chain ends in the root, so each issued Secret's `ca.crt`
    is the root a client trusts."""
    chain, key = issuer.certificate + issuer.root, issuer.key
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "kubernetes.io/tls",
        "metadata": {"name": CA_SECRET, "namespace": CERT_MANAGER_NAMESPACE},
        "data": {
            "tls.crt": base64.b64encode(chain.encode()).decode(),
            "tls.key": base64.b64encode(key.encode()).decode(),
        },
    }
    cluster_issuer = {
        "apiVersion": "cert-manager.io/v1",
        "kind": "ClusterIssuer",
        "metadata": {"name": name},
        "spec": {"ca": {"secretName": CA_SECRET}},
    }
    await retry("the run's intermediate CA", lambda: apply(api, secret), cp)
    # The webhook may still refuse for a moment after its Deployment is
    # Available: a 500, which `retry` asks again.
    made = await retry(f"the ClusterIssuer {name}", lambda: apply(api, cluster_issuer), cp)
    await wait_for_condition(made, "Ready", cp)
    cp.say(f"[k8s] ClusterIssuer {name} signs with the run's intermediate CA")
