# How the Kubernetes nodes work

`modules/k8s.nix` makes a guest a kubeadm node, and `vivarium_k8s.bring_up`
makes a cluster of the nodes. [](guides/clusters.md) tells how to use them.
`checks.k8s` is the largest test of both: one control plane and two workers,
then a pod on one worker that reaches a Service with its pod on the other. It
passes only when the CNI bridge, the routes between the nodes, kube-proxy's
rules and cluster DNS all work.

## The images hold no files

Every guest sees its closure in the host's store. An image with its own glibc
would make containerd unpack, onto a virtual disk, what the node can already
read. So `modules/k8s-images.nix` builds each image as a few symlinks into
`/nix/store` (`includeStorePaths = false`), and `modules/k8s.nix` mounts the
store into every container through containerd's `base_runtime_spec`.

- **kubeadm's own patches do not reach far enough.** They stop before
  kube-proxy, which kubeadm applies from a manifest of its own. kube-proxy with
  its closure costs 152 MiB; every image here together costs 14 MiB.
- **`kubectl get pod -o yaml` does not show the mount.** When a container
  cannot find `/nix/store`, look in `modules/k8s.nix`.
- **The pause image holds its closure.** containerd builds the pod sandbox's
  OCI spec without that file.

## Add an image

Add it to `imageSpecs` in `modules/k8s-images.nix`. A layered image is a
gzipped tar, so Nix sees no reference in it to the paths its symlinks name.
`modules/k8s.nix` states the dependency through `system.extraDependencies`,
from the list of the image specs. An image that is not in the list has
dangling symlinks, and runc reports `executable file not found in $PATH`.

## A node knows only itself

`modules/k8s.nix` describes one node. Which node joins which, which `/24` each
one got and the routes between them are `bring_up`'s work, which sees every
node at once.

## Check a change

The cluster wants about 5 GB of memory. Three smaller checks answer most
questions sooner, and CI runs them first:

```console
$ nix build --file . checks.check-k8s-images   # are these the images kubeadm wants?
$ nix build --file . checks.check-k8s-config   # does kubeadm accept the configuration?
$ nix build --file . checks.containerd         # does a container run at all? one guest
```

`checks.containerd` starts one container by hand through CRI, from an image
that holds one symlink. A missing kernel option, an image that did not import
or a wrong store mount shows there in about a minute.
