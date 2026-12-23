"""One run of a kept cluster: the first makes a ConfigMap, the next finds it.

The control plane keeps its cluster and the worker keeps nothing, so a
second run resumes on the control plane and joins the worker again in
place of its old Node, and deletes a Node no guest is. The first run
loads an image; the second finds a pod of it running from the control
plane's kept containerd.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import anyio
from kr8s.asyncio import Api
from kr8s.asyncio.objects import ConfigMap, Node, Pod
from vivarium_k8s import (
    CONTROL_PLANE_TAINT,
    apply_all,
    bring_up,
    cluster,
    condition,
    delete,
    find,
    listed,
    load_images,
    pod_state,
    raw,
    until,
)
from vivarium_k8s.images import held_images, image_ids
from vivarium_runner import Machine, Machines

PROBE = "kept-probe"
# A Node no guest is, as a worker gone from the test leaves one.
GONE = "gone"
IMAGE = "vivarium.test/loaded:1"
WAIT = 180


def pod(name: str) -> str:
    return f"""apiVersion: v1
kind: Pod
metadata: {{name: {name}}}
spec:
  nodeName: cp
  containers:
  - name: main
    image: {IMAGE}
    imagePullPolicy: Never
    command: [/bin/sh, -c, "sleep 100000"]
"""


async def state(api: Api, cp: Machine, name: str, wanted: str) -> None:
    async def check() -> tuple[bool, str]:
        found = await find(Pod, name, api)
        said = "no pod" if found is None else pod_state(raw(found))
        return said == wanted, said

    await until(f"pod {name} to be {wanted}", check, WAIT, cp)


async def load(vms: Machines, api: Api, cp: Machine) -> None:
    """Never pulled before the load, running after it."""
    [unloaded] = await apply_all(api, pod("unloaded"))
    await state(api, cp, "unloaded", "ErrImageNeverPull")
    await delete(unloaded, cp)
    # A copy outside the store, as `docker save` writes one: the /artifacts route.
    copy = vms.artifacts / "loaded.tar.gz"
    await anyio.to_thread.run_sync(shutil.copyfile, vms.settings["loaded"], copy)
    loaded = await load_images(vms, [copy])
    if sorted(loaded) != sorted(vms.settings["kubernetes"]["nodes"]) or any(
        images != [IMAGE] for images in loaded.values()
    ):
        raise RuntimeError(f"load_images reported {loaded}")
    await apply_all(api, pod("loaded"))
    await state(api, cp, "loaded", "Running")
    print(f"[k8s-kept] loaded {IMAGE} into {sorted(loaded)}; its pod runs", flush=True)
    await same_tag(vms, cp, copy)


async def held(cp: Machine) -> str | None:
    return held_images((await cp.succeed("crictl images -o json")).stdout).get(IMAGE)


async def same_tag(vms: Machines, cp: Machine, first: Path) -> None:
    """A load skips an image the node holds with the same ID, and replaces
    one a rebuild gave the same tag."""
    second = Path(vms.settings["rebuilt"])
    original, rebuilt = image_ids(first)[IMAGE], image_ids(second)[IMAGE]
    if original is None or rebuilt is None or original == rebuilt:
        raise RuntimeError(f"the two builds of {IMAGE} need two known IDs: {original}, {rebuilt}")
    for tarball, wanted in [(first, original), (second, rebuilt), (first, original)]:
        await load_images(vms, [tarball], [cp.name])
        if (found := await held(cp)) != wanted:
            raise RuntimeError(f"after loading {tarball.name}, {cp.name} holds {IMAGE} as {found}, not {wanted}")
    print(f"[k8s-kept] a rebuild of {IMAGE} under the same tag replaced it, and back", flush=True)


async def test(vms: Machines) -> None:
    cp = await bring_up(vms, schedulable=True)
    api = await cluster(vms)
    probe = await find(ConfigMap, PROBE, api)
    uid = "" if probe is None else probe.metadata.uid
    made = vms.state.get("probe")
    if made is None:
        if uid:
            raise RuntimeError(f"a blank cluster already has {PROBE} ({uid})")
        probe = ConfigMap({"metadata": {"name": PROBE}, "data": {"run": "1"}}, api=api)
        await probe.create()
        uid = probe.metadata.uid
        vms.state["probe"] = uid
        print(f"[k8s-kept] made {PROBE} {uid}", flush=True)
        await load(vms, api, cp)
        await Node({"metadata": {"name": GONE}}, api=api).create()
    elif uid != made:
        raise RuntimeError(f"the kept cluster has {PROBE} {uid or '(none)'}, the last run made {made}")
    else:
        print(f"[k8s-kept] found {PROBE} {uid} from the last run", flush=True)
        if await find(Node, GONE, api) is not None:
            raise RuntimeError(f"the resumed cluster keeps the Node {GONE}, which no guest is")
        await state(api, cp, "loaded", "Running")
        print(f"[k8s-kept] the pod of {IMAGE} runs again, from the kept containerd", flush=True)
    taints = raw(await Node.get(cp.name, api=api))["spec"].get("taints", [])
    if CONTROL_PLANE_TAINT in [each["key"] for each in taints]:
        raise RuntimeError(f"{cp.name} keeps {CONTROL_PLANE_TAINT}")
    nodes = await listed(Node, api)
    wanted = len(vms.settings["kubernetes"]["nodes"])
    # A first run has one Node more: the one no guest is, which never gets Ready.
    if sum(condition(raw(node), "Ready") for node in nodes) != wanted:
        raise RuntimeError(f"not every node is Ready: {[(n.name, raw(n)['status'].get('conditions')) for n in nodes]}")
