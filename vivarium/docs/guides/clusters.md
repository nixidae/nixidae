# Run a Kubernetes cluster

`vivarium.recipes.kubernetes` makes guests into kubeadm nodes. The images
come from the Nix store, so the cluster needs no registry and no network.

```{literalinclude} clusters/cluster.nix
:language: nix
```

```{literalinclude} clusters/cluster.py
:language: python
```

```console
$ nix build --file cluster.nix demo --print-build-logs         # in the sandbox
$ vivarium up demo --file cluster.nix                          # keep the cluster up
$ vivarium shell demo -- kubectl get nodes
$ vivarium down demo
```

The recipe imports `modules/k8s.nix` into every guest. Each guest with
`services.vivarium-k8s.enable` is a node. A guest without it, such as a
client, stays out of the cluster. `bring_up` runs `kubeadm init` and
`join`, waits until every node is Ready, and writes a kubeconfig for the
host. [](../kubernetes-options.md) lists what a node can set.

## Ask the cluster's API from a phase

A phase asks the API from the host, through [kr8s](https://docs.kr8s.org):

```python
from kr8s.asyncio.objects import Service
from vivarium_k8s import apply_all, bring_up, cluster, raw, wait_for_pod
from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    cp = await bring_up(vms)
    api = await cluster(vms)
    await apply_all(api, MANIFEST)
    await wait_for_pod(api, cp, "web")
    print(raw(await Service.get("web", api=api))["spec"]["clusterIP"])
```

`MANIFEST` is YAML text. The recipe puts kr8s in the run's Python, so a test
does not add it. `kubectl` is on each node too, for a request that must come
from there. [](../python-api.md#kubernetes) lists the functions.

- `wait_for_pods` looks in `kube-system` unless you give `namespace=`.
  `wait_for_pod` looks in `default`.
- `vivarium_k8s.until(what, check, timeout, cp)` is for a check that asks the
  API. The check is an async function that returns `(done, evidence)`, and an API server that gives no answer counts as "not
  yet". A wait that fails reports the events, the pods that do not run, and the
  logs of the kubelet and the container runtime.
- `cluster` needs the kubeconfig that `bring_up` writes. Call it after
  `bring_up`, in the same phase or in a later one.

## Give the cluster storage

`services.vivarium-k8s.persistentVolumes = 4;` gives a node four hostPath
volumes, and the cluster a default StorageClass named `standard`. A chart
that names no class needs one.

## Load an image into a live cluster

`vivarium load` imports image tarballs into every node of a live run, as
`kind load image-archive` does (nixidae/nixidae#1591):

```console
$ docker save my-operator:dev > op.tar        # or a dockerTools image, or an OCI archive
$ vivarium load k8s-host op.tar               # or: vivarium load --out DIR op.tar
{
  "cp": [
    "docker.io/library/my-operator:dev"
  ]
}
```

stdout is the images each node now has, as the runtime names them.
`--node N` (repeatable) loads into those nodes only. A tarball may be
gzipped or not. One outside the store is linked into each node's
`/artifacts` for the import and removed after it; one in the store
reaches the node through its store view. A phase does the same with
`await vivarium_k8s.load_images(vms, [path])`.

Nothing serves the image, so a pod that runs it says
`imagePullPolicy: IfNotPresent` or `Never`. A `:latest` tag defaults to
`Always`, and `load` warns about it. A new image under the same tag
reaches only pods that start after the load: delete the running ones.
Each image must hold its own files. An image whose layers link into
`/nix/store` (`dockerTools` with `includeStorePaths = false`) goes in
`services.vivarium-k8s.extraImages`, which the node imports at boot.

With `persist`, a node keeps what was loaded: after `down` and `up` the
pods run again with no new load (`checks.k8s-kept`).

## Run several control planes

Give more than one node `services.vivarium-k8s.role = "control-plane"`
and put the run behind its router (nixidae/nixidae#1592):

```nix
mkTest {
  vivarium.recipes.kubernetes.enable = true;
  router.enable = true;
  nodes.cp1 = { services.vivarium-k8s = { enable = true; role = "control-plane"; }; };
  nodes.cp2 = { services.vivarium-k8s = { enable = true; role = "control-plane"; }; };
  nodes.cp3 = { services.vivarium-k8s = { enable = true; role = "control-plane"; }; };
}
```

The router balances the API endpoint, 10.0.2.4:6443, over the
control planes whose `/readyz` answers (`modules/k8s-api.nix`). Every
node reaches the API there (`controlPlaneEndpoint`). `bring_up` runs
`kubeadm init` on `cp_name`, or the first control plane by name, and
joins the others one at a time with `--control-plane`. Each runs etcd.
The host's `access/kubeconfig` goes through the router's forward, so it
outlives any one control plane. In an environment, the control planes
keep their cluster together or not at all: `persist` is the same on
each. `checks.k8s-ha` stops one API server and reads and writes through
the endpoint.

## Run several clusters

Give each node a `services.vivarium-k8s.cluster`. Nodes with the same
name form one cluster; the default is `kubernetes`. Bring each cluster
up with its own `bring_up`, in phases whose `nodes` are that cluster's,
so they run at the same time:

```nix
mkTest {
  vivarium.recipes.kubernetes.enable = true;
  nodes.east = { services.vivarium-k8s = { enable = true; role = "control-plane"; cluster = "east"; }; };
  nodes.west = { services.vivarium-k8s = { enable = true; role = "control-plane"; cluster = "west"; }; };
  phases.east = { script = ./up.py; nodes = [ "east" ]; after = [ "boot" ]; };
  phases.west = { script = ./up.py; nodes = [ "west" ]; after = [ "boot" ]; };
}
```

`bring_up(vms, cp_name="east")` takes the cluster of `cp_name`;
`cluster=` names it outright. The cluster name is kubeadm's
`clusterName` too. The host gets `access/<cluster>/kubeconfig` per
cluster, with the context and user named after the cluster, and
`KUBECONFIG` lists every one: `kubectl --context west get nodes`.
Clusters on one segment need different `podSubnet` values only when
their pods talk to each other. The router serves one cluster: several
control planes and `loadBalancer` need a run with one cluster.
`checks.k8s-clusters`.

## Add a worker to a live cluster

Declare a template that makes a worker, on the cluster's segment, and
give the segment the addresses its instances take
(nixidae/nixidae#1592):

```nix
mkTest {
  vivarium.recipes.kubernetes.enable = true;
  nodes.cp = { services.vivarium-k8s = { enable = true; role = "control-plane"; };
               vivarium.lan = { network = "k8s"; address = "10.100.0.1/24"; }; };
  segments.k8s.instanceAddresses = [ "10.100.0.100/24" ];
  templates.worker = {
    services.vivarium-k8s = { enable = true; role = "worker"; };
    vivarium.lan.network = "k8s";
  };
}
```

Then add and remove workers while the run goes:

```console
$ vivarium node add k8s w1          # or: vivarium node add --out DIR w1 [--template worker]
{
  "ip": "10.100.0.100",
  "name": "w1"
}
$ vivarium node rm k8s w1
```

`node add` launches the instance, joins it with its own address as the
Node's InternalIP, and routes the pods of every node to it and back. It
returns when the Node is Ready. `node rm` drains and deletes the Node,
removes its routes and stops the instance. A phase does the same with
`await vivarium_k8s.add_node(vms, "worker", "w1")` and
`remove_node(vms, "w1")`. `--template` names the template when the run
has more than one.

A template's worker has no `persistentVolumes` and no `persist`: each
needs a fact the instance has only at run time. In a run with a router,
the instance sits behind it as every node does, so a cluster with several
control planes or a `loadBalancer` takes it too. The router leases it the
address of its index, and its Node carries that address in the label
`vivarium.dev/uplink-address`, which the router's LoadBalancer controller
routes to. When an environment comes up again,
`bring_up` deletes the Node of each instance, since no guest is it then.
`checks.k8s-add` adds two workers, checks their addresses and their pods,
and removes one.

## Reach Services by name

`vivarium.recipes.kubernetes.loadBalancer.enable` puts the cluster behind
the run's router (`checks.k8s-lb`, nixidae/nixidae#1584):

- The router routes the cluster's Service and pod ranges to the nodes.
- `vivarium-lb` on the router gives each `type: LoadBalancer` Service an
  address from `loadBalancer.pool` (default `10.200.0.0/24`) and routes it
  to the nodes. The address shows as the Service's `EXTERNAL-IP`. Other
  guests of the run reach it too.
- The router serves a SOCKS5 proxy that resolves `cluster.local` names
  inside the lab. The host reaches it through a forward of the router's
  port 1080. The session serves a split proxy on the host in front of it:
  lab names (`vivarium.router.socks.domains`) and lab addresses go
  through the router's proxy, every other connection goes straight out
  from the host. The run exports it as `VIVARIUM_PROXY`, a `socks5h://`
  URL, and [`vivarium shell`](environments.md#work-in-a-shell-that-reaches-the-lab)
  sets the proxy variables from it:

```console
$ vivarium up checks.k8s-lb
$ vivarium shell k8s-lb
$ curl http://web.default.svc.cluster.local/
$ curl http://10.200.0.1/
```

`socks5h://`, not `socks5://`, makes the proxy resolve the name, not the
host. [`vivarium browser`](environments.md#open-a-browser-into-the-lab) sets up a
browser this way. A program that cannot use a proxy cannot reach the
cluster this way yet.

`vivarium.router.routes`, `vivarium.router.inside` and
`vivarium.router.socks` are the router's own options; the recipe sets
them. A lab without Kubernetes can set them on `nodes.router`.

A program on the router itself has no way out: the uplink is in a VRF,
and the router runs no resolver. `vivarium.router.egress = true` on
`nodes.router` gives its own programs the uplink as a guest has it, for
a service on the router that pulls, such as a container.

## Trust the cluster's HTTPS

`vivarium.recipes.kubernetes.certManager.enable` runs cert-manager with a
ClusterIssuer `vivarium`. A `Certificate` or an Ingress that names it gets
a certificate the host can trust:

```yaml
cert-manager.io/cluster-issuer: vivarium   # an Ingress annotation
```

The issuer signs with a CA made for the run. Its root is yours, made once
in `~/.local/state/vivarium/ca` (platformdirs' state directory, or the one
`VIVARIUM_STATE` names). The root's key never leaves the host. Each run
writes two files to `access/`:

- `ca.pem`: the root. Import it into a browser once; every later run
  chains to it.
- `ca-bundle.pem`: the host's public roots and the root, for programs that
  read one file.

The run exports `SSL_CERT_FILE` (OpenSSL, Go on Linux, Python's ssl),
`REQUESTS_CA_BUNDLE` and `CURL_CA_BUNDLE` as the bundle, and
`NODE_EXTRA_CA_CERTS` as `ca.pem`: Node adds it to its own roots.
`SSL_CERT_FILE` replaces a program's roots, so it names the bundle. In
`vivarium shell k8s-lb`:

```console
$ curl https://web-tls.default.svc.cluster.local/
```

Browsers read no variable. `vivarium browser` starts one that trusts the
root without a change to your own browser profile
([Open a browser into the lab](environments.md#open-a-browser-into-the-lab)). To trust it in your own profile instead, import
`access/ca.pem` once: Chromium on Linux reads `~/.pki/nssdb`
(`certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n "vivarium lab root" -i
ca.pem`), and Firefox has its own store (Settings, Certificates).

Both CAs carry X.509 name constraints. They sign only for `cluster.local`,
`test`, `internal`, `localhost` and private addresses, so a cluster that
leaks the run's key cannot impersonate a public site. OpenSSL 3.5, Go
1.27, Chromium 157 and Firefox 160 enforce this (nixidae/nixidae#1584),
and `checks.k8s-lb` checks it with curl.

A test phase gets the same CA with `await vms.trust.issuer()`. A run that
never asks makes nothing.
