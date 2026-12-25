"""Two clusters in one run, each brought up by its own phase.

The phases `east` and `west` hold one node each and run at the same
time: each `bring_up` reads only its own cluster's nodes. The phase
`test` holds both, and checks that neither cluster lists the other's
node, and that the host reaches each one through its context in the
exported `KUBECONFIG`.
"""

from __future__ import annotations

import json

import anyio
import yaml
from kr8s.asyncio.objects import Node
from vivarium_k8s import ADMIN_CONF, bring_up, cluster, clusters, kubeconfig_path, listed
from vivarium_runner import Machines

CLUSTERS = ["east", "west"]


async def host_nodes(vms: Machines, context: str) -> list[str]:
    env = {"KUBECONFIG": ":".join(str(kubeconfig_path(vms, name)) for name in CLUSTERS)}
    done = await anyio.run_process(
        [vms.settings["kubectl"], "--context", context, "get", "nodes", "--output", "json"], env=env, check=False
    )
    if done.returncode != 0:
        raise RuntimeError(f"the host's kubectl --context {context} failed: {done.stderr.decode()}")
    return [item["metadata"]["name"] for item in json.loads(done.stdout)["items"]]


async def test(vms: Machines) -> None:
    if vms.phase in CLUSTERS:
        await bring_up(vms, cp_name=vms.phase)
        return

    if clusters(vms) != CLUSTERS:
        raise RuntimeError(f"the run lists the clusters {clusters(vms)}, not {CLUSTERS}")
    for name in CLUSTERS:
        found = [node.name for node in await listed(Node, await cluster(vms, name))]
        if found != [name]:
            raise RuntimeError(f"{name}'s API lists the Nodes {found}, not only {name}")
        info = yaml.safe_load(await vms[name].files.read_text(ADMIN_CONF))["clusters"][0]["name"]
        if info != name:
            raise RuntimeError(
                f"{name}'s admin kubeconfig names the cluster {info!r}, not kubeadm's clusterName {name}"
            )
        seen = await host_nodes(vms, name)
        if seen != [name]:
            raise RuntimeError(f"the host's context {name} lists {seen}, not only {name}")
        print(f"[k8s-clusters] {name}: one Node, from kr8s and from the host's kubectl", flush=True)
