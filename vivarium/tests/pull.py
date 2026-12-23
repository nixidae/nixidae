#!/usr/bin/env python3
"""A cluster built the way a real one is: images pulled, nothing patched.

`tests/k8s.py` builds every image out of nixpkgs and imports it before
kubelet starts, so that a cluster is possible inside a build sandbox. The
price is a node that is not like other nodes: `/nix/store` is mounted into
the static pods, CoreDNS and kube-proxy, and `imagePullPolicy` is `Never`
everywhere. Anything whose job is to put a store into a pod therefore
passes here with its subject switched off.

This asks the other question. `services.vivarium-k8s.images = "pull"` turns all
of that off: kubeadm fetches from `registry.k8s.io`, no patch is applied,
nothing is imported. What comes up is an ordinary kubeadm node.

**Outside the build sandbox only, and it cannot be otherwise** -- a sandbox
has no network, so there is nothing to pull from:

    nix run --file . internal.k8s-pull.driver     # and k8s-pull.uml.driver
"""

from __future__ import annotations

from kr8s.asyncio.objects import DaemonSet, Pod
from vivarium_k8s import KUBE_DNS, KUBE_PROXY, apply_all, bring_up, cluster, logs, pod_state, raw, until
from vivarium_runner import Machines

# Nothing built it, nothing imported it, and it is not in the guest's Nix
# store: the only way this pod runs is a pull over the network.
WORKLOAD = "registry.k8s.io/e2e-test-images/busybox:1.29-4"

POD = f"""
apiVersion: v1
kind: Pod
metadata:
  name: pulled
spec:
  restartPolicy: Never
  containers:
    - name: pulled
      image: {WORKLOAD}
      command: ["sh", "-c", "echo pulled-ok"]
"""


async def test(vms: Machines) -> None:
    cp = await bring_up(vms, addons=(KUBE_PROXY, KUBE_DNS))
    api = await cluster(vms)

    # The node is stock. Under `images = "nix"` every one of these would
    # carry a nix-store volume, and that is the difference this test is
    # here to keep.
    specs = {name: raw(await Pod.get(name, "kube-system", api))["spec"] for name in ("kube-apiserver-cp", "etcd-cp")}
    specs["kube-proxy"] = raw(await DaemonSet.get("kube-proxy", "kube-system", api))["spec"]["template"]["spec"]
    for name, spec in specs.items():
        volumes = [volume["name"] for volume in spec.get("volumes", [])]
        assert volumes and "nix-store" not in volumes, f"{name} still has the store mounted: {volumes}"
    print("[test] the control plane has no store mounted into it")

    # And the images really came from a registry rather than from a
    # tarball somebody imported.
    images = (await cp.succeed("crictl images --output json")).stdout
    assert "registry.k8s.io/kube-apiserver" in images, "no upstream apiserver image"
    print("[test] images are the upstream ones")

    await apply_all(api, POD)

    async def ran() -> tuple[bool, str]:
        found = raw(await Pod.get("pulled", api=api))
        return found["status"].get("phase") == "Succeeded", pod_state(found)

    await until(f"the pod to pull {WORKLOAD} and run", ran, 300, cp)
    said = await logs(await Pod.get("pulled", api=api))
    assert "pulled-ok" in said, f"the pod ran but said {said!r}"
    print(f"[test] a pod pulled {WORKLOAD} and ran it")
