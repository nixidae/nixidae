from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import kr8s
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.x509.oid import NameOID
from vivarium_k8s import bootstrap_token, ca_hash, condition, manifests, pod_ready, pod_state, rolled_out, unanswered
from vivarium_k8s.api import MIRROR, evictable
from vivarium_k8s.waits import by_owner, not_running, tail


def answered(status: int, said: str = "said") -> kr8s.ServerError:
    return kr8s.ServerError(said, response=httpx.Response(status))


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (answered(500), True),
        (answered(503), True),
        (kr8s.ServerError("no response"), True),
        (kr8s.APITimeoutError("late"), True),
        (httpx.ConnectError("refused"), True),
        (answered(403, 'pods is forbidden: User "kubernetes-admin" cannot list resource "pods"'), True),
        (answered(403, 'admission webhook "policy" denied the request'), False),
        (answered(403, 'pods is forbidden: User "system:serviceaccount:a:b" cannot list resource "pods"'), False),
        (answered(404), False),
        (kr8s.NotFoundError("gone"), False),
        (RuntimeError("the test's own"), False),
    ],
)
def test_only_a_missing_verdict_is_waited_out(error: Exception, expected: bool) -> None:
    assert unanswered(error) is expected


def test_manifests_keep_their_order_and_open_a_list() -> None:
    text = """
# a comment before the first document
---
{kind: Namespace, apiVersion: v1, metadata: {name: a}}
---
kind: List
apiVersion: v1
items:
- {kind: ConfigMap, apiVersion: v1, metadata: {name: b}}
- {kind: ConfigMap, apiVersion: v1, metadata: {name: c}}
---
{kind: Pod, apiVersion: v1, metadata: {name: d}}
"""
    assert [each["metadata"]["name"] for each in manifests(text)] == ["a", "b", "c", "d"]


def test_ca_hash_is_the_digest_kubeadm_pins() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "kubernetes")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    digest = hashes.Hash(hashes.SHA256())
    digest.update(key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo))
    assert ca_hash(certificate.public_bytes(Encoding.PEM)) == f"sha256:{digest.finalize().hex()}"


def test_a_bootstrap_token_names_its_secret() -> None:
    token, secret = bootstrap_token(datetime(2026, 1, 1, tzinfo=UTC))
    token_id, _, token_secret = token.partition(".")
    assert (len(token_id), len(token_secret)) == (6, 16)
    assert secret["metadata"]["name"] == f"bootstrap-token-{token_id}"
    assert secret["stringData"]["token-secret"] == token_secret
    assert secret["stringData"]["expiration"] == "2026-01-01T02:00:00+00:00"


def test_a_null_condition_list_is_no_condition() -> None:
    assert not condition({"status": {"conditions": None}}, "Established")
    assert not condition({}, "Ready")
    assert condition({"status": {"conditions": [{"type": "Ready", "status": "True"}]}}, "Ready")
    assert not condition({"status": {"conditions": [{"type": "Ready", "status": "Unknown"}]}}, "Ready")


def pod(**metadata: Any) -> dict[str, Any]:  # noqa: ANN401 -- a Pod's metadata
    return {"metadata": {"name": "a", "namespace": "x", **metadata}, "spec": {"containers": [{}, {}]}}


def test_a_drain_leaves_daemonset_and_static_pods() -> None:
    assert evictable(pod())
    assert evictable(pod(ownerReferences=[{"kind": "ReplicaSet", "controller": True}]))
    assert not evictable(pod(ownerReferences=[{"kind": "DaemonSet", "controller": True}]))
    assert not evictable(pod(annotations={MIRROR: "abc"}))


def test_pod_columns() -> None:
    waiting = pod() | {
        "status": {
            "phase": "Pending",
            "containerStatuses": [
                {"ready": True, "state": {"running": {}}},
                {"ready": False, "state": {"waiting": {"reason": "ErrImageNeverPull"}}},
            ],
        }
    }
    assert (pod_state(waiting), pod_ready(waiting)) == ("ErrImageNeverPull", "1/2")
    assert pod_state(pod(deletionTimestamp="now")) == "Terminating"
    assert pod_state(pod()) == "Unknown"


def test_a_rollout_is_done_for_the_generation_asked_for() -> None:
    status = {"observedGeneration": 1, "desiredNumberScheduled": 2, "updatedNumberScheduled": 2, "numberAvailable": 2}
    daemonset = {"kind": "DaemonSet", "metadata": {"generation": 1}, "status": status}
    assert rolled_out(daemonset)
    assert not rolled_out(daemonset | {"metadata": {"generation": 2}})
    assert not rolled_out(daemonset | {"status": status | {"numberAvailable": 1}})


def test_the_report_names_the_pods_that_do_not_run() -> None:
    phases = ("Running", "Pending", "Succeeded", "Failed")
    listing = {"items": [{"metadata": {"namespace": "n", "name": p}, "status": {"phase": p}} for p in phases]}
    assert not_running(json.dumps(listing)) == [("n", "Pending"), ("n", "Failed")]
    assert not_running("The connection to the server was refused") == []


def test_the_report_splits_a_tests_pods_from_the_control_planes() -> None:
    system, own = "/var/log/pods/kube-system_etcd_1/etcd/0.log", "/var/log/pods/default_web_2/web/0.log"
    assert by_owner([system, own]) == ([own], [system])
    assert tail("a\nb\nc", 2) == "b\nc"
