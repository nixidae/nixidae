"""Workers added to a running cluster from a template, and one removed again.

Each instance must register the address the runner gave it, not the
relay's address every guest shares: a wrong one can still go Ready. So
this checks the Node's InternalIP, an exec into a pod on the new
node (the API server dials its kubelet there), and pods on every node
reaching each other.
"""

from __future__ import annotations

from kr8s.asyncio.objects import Node, Pod
from vivarium_k8s import (
    add_node,
    apply_all,
    bring_up,
    cluster,
    find,
    listed,
    raw,
    remove_node,
    run_in,
    until,
    wait_for_pod,
)
from vivarium_runner import Machine, Machines

POD = """
apiVersion: v1
kind: Pod
metadata:
  name: {name}
spec:
  nodeName: {node}
  containers:
  - name: web
    image: {image}
    imagePullPolicy: Never
    command:
    - /bin/sh
    - -c
    - mkdir -p /www && echo {name} > /www/index.html && exec /bin/httpd -f -p 8080 -h /www
    volumeMounts:
    - name: nix-store
      mountPath: /nix/store
      readOnly: true
  volumes:
  - name: nix-store
    hostPath:
      path: /nix/store
      type: Directory
"""
WAIT = 120


def internal_ip(node: Node) -> str:
    return str(next(a["address"] for a in raw(node)["status"]["addresses"] if a["type"] == "InternalIP"))


async def reaches(cp: Machine, source: Pod, target: Pod) -> None:
    """Pod *source* gets pod *target*'s page from its address."""

    async def check() -> tuple[bool, str]:
        ok, said = await run_in(source, "wget", "-T", "5", "-qO-", f"http://{raw(target)['status']['podIP']}:8080/")
        return ok and target.name in said, said

    await until(f"{source.name} to reach {target.name}", check, WAIT, cp)


async def test(vms: Machines) -> None:
    cp = await bring_up(vms)
    api = await cluster(vms)
    workers = [await add_node(vms, "worker", name) for name in ("w1", "w2")]

    for vm in workers:
        registered = internal_ip(await Node.get(vm.name, api=api))
        if registered != vm.ip:
            raise RuntimeError(f"{vm.name} registered {registered}, not its address {vm.ip}")
        # kubelet takes the last --node-ip. 0.0.0.0 makes it guess, and the
        # guess can land on the same address as above.
        argv = (await vm.succeed("tr '\\0' '\\n' < /proc/$(pidof kubelet)/cmdline")).stdout.split()
        given = [arg.removeprefix("--node-ip=") for arg in argv if arg.startswith("--node-ip=")]
        if given[-1:] != [vm.ip]:
            raise RuntimeError(f"{vm.name}'s kubelet runs with --node-ip {given}, not {vm.ip}")
    print(f"[k8s-add] {', '.join(f'{vm.name} on {vm.ip}' for vm in workers)}", flush=True)

    image = vms.settings["workloadImage"]
    names = [cp.name, *(vm.name for vm in workers)]
    for node in names:
        await apply_all(api, POD.format(name=f"on-{node}", node=node, image=image))
    pods = {node: await wait_for_pod(api, cp, f"on-{node}") for node in names}

    for vm in workers:
        ok, said = await run_in(pods[vm.name], "true")
        if not ok:
            raise RuntimeError(f"`true` in the pod on {vm.name} failed: {said}")
    for source in names:
        for target in names:
            if source != target:
                await reaches(cp, pods[source], pods[target])
    print(f"[k8s-add] pods on {names} reach each other", flush=True)

    await remove_node(vms, "w1")
    if "w1" in vms or "w1" in [node.name for node in await listed(Node, api)]:
        raise RuntimeError("w1 is still there after remove_node")
    # Its Node's deletion alone leaves the pod until the pod garbage collector's next sweep.
    if await find(Pod, "on-w1", api) is not None:
        raise RuntimeError("remove_node deleted w1 before its pod was evicted")
    await reaches(cp, pods[cp.name], pods["w2"])
    print("[k8s-add] w1 removed; w2 still answers", flush=True)
