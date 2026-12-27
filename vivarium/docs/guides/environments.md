# Keep guests up as an environment

Any test can be an environment: its phases set it up, and then the
guests stay up until you stop them. This one is a Kubernetes cluster:

```console
$ vivarium up checks.k8s-host
[vivarium] environment k8s-host: /home/me/.local/state/vivarium/envs/k8s-host
$ vivarium shell k8s-host -- kubectl get pods -A
$ ssh -F ~/.local/state/vivarium/envs/k8s-host/ssh_config cp
$ vivarium ps
ready	k8s-host	k8s-host	/home/me/.local/state/vivarium/envs/k8s-host
$ vivarium down k8s-host
$ vivarium rm k8s-host
```

An environment has a name: the test's `name`, or `--name` for a second
one of the same test. Its directory is `envs/<name>` in the user's state
directory (platformdirs: `~/.local/state/vivarium` on Linux,
`~/Library/Application Support/vivarium` on macOS). The variable
`VIVARIUM_STATE` names another directory for the environments and the lab
CA. `up` refuses a name that is up. `--out DIR` instead of a name keeps the directory where you
say; `down --out DIR` stops it.

`up` starts `vivarium run <attr> --hold` in the background, with its
output in `<out>/run.log`. It returns when every phase passed and the
run says `ready`. It exits 0 and prints `<out>/access.json` on stdout. A
phase that fails pauses the run with the guests up, as
`--break-on-failure` does, and `up` exits 4.

## Keep it past your session

The run detaches in a session of its own, but it stays in its caller's
cgroup. When that cgroup stops (a terminal's scope, a CI job, an agent's
session), the environment stops with it. `up --daemonize` runs it as a
transient unit of your systemd user manager instead, outside the caller:

```console
$ vivarium up checks.k8s-host --daemonize
[vivarium] started the run as vivarium-k8s-host.service, pid 378902, output in ...
$ systemctl --user status vivarium-k8s-host
```

The unit gets your environment by name, never by value on the command
line, and your working directory. `vivarium down` stops it as before;
`systemctl --user stop vivarium-NAME` does too, with the same teardown.
The unit ends when you log out, unless you enable lingering
(`loginctl enable-linger`); vivarium does not enable it. Without a
systemd user manager (macOS, most containers) `--daemonize` says so and
the run detaches as without it.

## Reach the guests

The way in is in the environment's directory, written before any guest boots:

- `access.json`: each guest's ssh address and forwards. The runner picks
  each forward's host port when the guest boots, so read it from here.
- `ssh_config`: `ssh -F <out>/ssh_config <guest>`, for a guest whose
  `vivarium.inbound` lists `{ guest = config.vivarium.sshPort; }`; no
  guest forwards ssh unless it asks. It logs in as root with the run's own
  key, `access/ssh_key`. sshd takes no password; the console takes
  `vivarium.rootPassword` (`uml` by default). For a client that cannot use
  this file, `vivarium.sshPasswordLogin = true` lets ssh take that password,
  from every user of the host.
- `access/`: what a phase writes for the host, through `vms.access`.
  `vivarium_k8s.bring_up` writes `access/kubeconfig` there, aimed at the
  host's forward of 6443. `modules/k8s.nix` forwards that port on a
  control plane by default, and `bring_up` opens a forward when a test's
  own `vivarium.inbound` leaves it out.
  The kubeconfig checks the name `kubernetes` in the server's
  certificate, not the forward address. The run empties `access/` when
  the guests go down. Only the user who started the run can open the
  directory, because a kubeconfig gives full control of the cluster.

A host port reaches only what `vivarium.inbound` names, or what a phase or
`vivarium switch` opens later. An entry with no `host`, such as
`{ guest = 6443; }`, takes any free host port; `access.json` says which.
A fixed `host` that another process holds fails the boot and names the
port. `--random-ports` binds any free port for every entry, as a
sandboxed check does; the MCP `start` passes it, so runs beside each
other never collide. `ctl`, `switch` and
`reload` work on a ready environment as on a paused run. `continue` at
ready runs the phases a `reload` added, then holds again. Only `stop`
ends the environment.

Without the `vivarium` CLI, `nix run --file . checks.k8s-host.up -- --out
./k8s` runs the same environment in the foreground.

## Stop, list and delete environments

`down` stops it, waits for the run to exit and exits 0 if every phase
passed, and keeps its directory. `vivarium ctl --out <dir> stop` does the
same. A stop before `ready` is an ordinary stop: exit 5. `ps` (or `ls`)
lists every live run on this host, with its state: `ready`, `paused` or
`running`, or `unanswered` for a run that is evaluating or busy; then
each environment that is `down`. `rm NAME` deletes a stopped
environment's directory (`--force` stops it first, and refuses when it
is still up after that), and `clean` deletes every one that is down.

A run holds a lock on `<dir>/run.lock` from before it evaluates to its
exit; the kernel lets go of it however the run ends, SIGKILL included.
That lock, not a pid or a socket, says whether a run is live. `up`
refuses a directory whose run is live, by name or by `--out`.

A live run's sockets are in the user's runtime directory
(`$XDG_RUNTIME_DIR/vivarium/runs/<key>`, `~/Library/Caches/TemporaryItems`
on macOS), not in its directory, so none outlives a reboot. `vivarium monitor` exits 6 at `ready`. The MCP server's
`start` takes `hold=True`.

A sandboxed `nix build` of the same attribute never holds: it runs the
phases and gives the verdict, so the check proves the environment comes
up.

## Keep data across runs

Each run of an environment boots fresh guests: the root is the run's own.
A guest keeps the paths it lists:

```nix
nodes.cp.vivarium.persist = [ "/var/lib/data" ];
```

Each path is a bind mount of a directory on one store per guest,
`envs/<name>/disks/<guest>`. Under UML, QEMU and krun the store is a
sparse raw disk (`vivarium.persistSize` MiB, 16 GiB by default) that the
guest formats as ext4 on its first run. A container guest's store is a
host directory. A changed configuration still boots, on the kept data.
A store stays with its kind of backend: a disk does not boot under the
container backend, nor a directory under the others. `rm` deletes the
stores. Every other run gets a blank store that lasts
the run, so a check proves the first run (`checks.kept`).

`down` powers the guests off, so the disks are clean. A run killed with
SIGKILL leaves them as a power cut would.

A phase reads two things from `state.json` in the environment's
directory:

- `vms.state`: a dict of the phase's own keys. The run writes it after
  each phase. A value must be JSON; another fails the phase that set it.
- `vms.previous`: each phase's state in the environment's last run that
  reached a verdict, such as `{"init": "passed"}`.

A phase whose work is done ends with `vms.skip(reason)`. It shows as
`unneeded` in `phases.json`, with the reason. The phases after it run,
and the run can pass; `skipped` still means that a dependency failed.
Every other run, a sandboxed check included, starts with both empty and
writes nothing, so a check proves the first run.

```python
async def test(vms):
    if vms.previous.get("cluster") == "passed" and await kept_cluster_answers(vms):
        vms.skip("the cluster on the kept disks answers")
    ...
    vms.state["initialized"] = True
```

Check the guest as well as the state: the state describes the last run,
not what is on the disk now.

A Kubernetes node sets `services.vivarium-k8s.persist = true` and lists
nothing itself: the node keeps `/etc/kubernetes`, `/var/lib/kubelet`, its
runtime's images (`/var/lib/containerd`, or `/var/lib/containers` under
CRI-O), the control plane's `/var/lib/etcd` and its PersistentVolumes. `bring_up` sees
`admin.conf` on the kept disk and does not run `kubeadm init` or `join`
again; it waits for the API server and does the rest as before. A worker
that keeps nothing (`persist` on the control plane alone) joins again on
each run, in place of its old Node. A Node that no guest of the run is,
such as a worker removed from the test, is deleted. It refuses a kept
cluster made from
another kubeadm configuration (another Kubernetes version, address or
kubelet setting): kubeadm reads that only at init. `vivarium rm` the
environment then. `checks.k8s-kept` runs one environment twice. `checks.k8s-host` keeps its cluster:

```console
$ vivarium up checks.k8s-host
$ vivarium shell k8s-host -- kubectl create configmap probe
$ vivarium down k8s-host
$ vivarium up checks.k8s-host        # [k8s] cp: resumes the kept cluster
$ vivarium shell k8s-host -- kubectl get configmap probe
```

etcd then writes to a disk and not to a tmpfs, in every run.

## Reach guests by name over HTTPS

`vivarium.recipes.lab.enable` gives a lab of NixOS guests names, HTTPS
and a way in from the host (nixidae/nixidae#1669). `examples/web-devenv`
is a whole environment that uses it, with a README of the commands, and
`checks.web-devenv` proves them.

```nix
mkTest {
  vivarium.recipes.lab.enable = true;
  nodes.web = { config, ... }: {
    vivarium.lab.names.api.ports.https = 8443;   # api.lab.test, on 8443
    vivarium.lab.tls = { enable = true; units = [ "nginx" ]; };
    services.nginx.virtualHosts."web.lab.test".sslCertificate = "${config.vivarium.lab.tls.directory}/cert.pem";
  };
}
```

- Each guest behind the run's router is `<guest>.lab.test`, plus each
  name in `vivarium.lab.names`. The router's SOCKS proxy answers them
  with no DNS server, and each guest has them in `/etc/hosts`.
  `vivarium.recipes.lab.domain` changes `lab.test`; it ends in `.test` or
  `.internal`, the only names the lab CA signs.
- A name's `ports.https` (or `ports.http`) adds an SRV record. The proxy
  follows it, so `https://api.lab.test/` from the host reaches 8443. A
  guest inside the lab names the port.
- `vivarium.lab.tls.enable` puts a certificate for the guest's names in
  `/var/lib/vivarium/tls` (`cert.pem`, `key.pem`), signed by the run's
  CA. The recipe's `lab` phase writes it once the guests are up. Each
  unit in `tls.units` starts once the key is there, in a group that
  reads it.
- A guest is up before its router lease, so its name can lead nowhere
  for a moment. The `lab` phase ends only when every named guest holds
  its address. A phase that needs names or certificates runs
  `after = [ "lab" ]`.
- `vivarium shell` and `vivarium browser` reach the names and trust the
  certificates.

Template instances get their addresses at run time, so they have no
names. `vivarium.recipes.kubernetes.loadBalancer` turns this recipe on
and adds `cluster.local`.

## Work in a shell that reaches the lab

`vivarium shell NAME` starts your shell (`$SHELL`) with a live run's
variables, as `nix develop` does. `vivarium shell NAME -- CMD` runs one
command. `vivarium env NAME` prints the same variables as `export` lines:
`eval "$(vivarium env NAME)"` in bash, `eval (vivarium env NAME)` in fish.
`--json` prints one object. `--out DIR` names a run that is no named
environment. A run that is not up is refused (exit 3): its ports may be
another run's now.

| variable | from |
| --- | --- |
| `VIVARIUM_ENVIRONMENT`, `VIVARIUM_OUT` | the environment's name and directory |
| `KUBECONFIG` | `vivarium_k8s.host_kubeconfig` |
| `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `NODE_EXTRA_CA_CERTS` | the lab CA, once a phase asked for it |
| `VIVARIUM_PROXY` | the session's split proxy in front of the router's, `vivarium.router.socks` |
| `ALL_PROXY`, `HTTPS_PROXY`, `HTTP_PROXY` (both cases), `NO_PROXY` | `VIVARIUM_PROXY`; `NO_PROXY` keeps the host's own forwards direct |

A public download goes straight out from the host, so it works in an
`--offline` run too. A program that cannot speak SOCKS fails with the
proxy variables set: Python's httpx without `socksio` refuses every URL.
So `shell` and `env` put `unproxy` first on `PATH`: `unproxy CMD` runs
CMD without them. `nix`, the other `nix-*` commands, `pynix` and
`vivarium` run that way by themselves. `--no-proxy` leaves out the proxy
variables and `unproxy`.

A phase adds a variable with `await vms.export(NAME, VALUE)`. The run
keeps them, and `env` and `shell` ask the live run for them on its
control socket (`vivarium ctl --out O env` prints them as JSON).

## Open a browser into the lab

`vivarium browser NAME` starts your default browser into a live run's
lab, and waits until you close it. `--url URL` opens a page; repeat it
for more. A URL with no scheme opens as `https://`. `--browser PROGRAM`
names a Chromium or Firefox family program instead.

```console
$ vivarium up checks.web-devenv
$ vivarium browser web-devenv --url web.lab.test --url api.lab.test
```

- The browser gets a profile of its own for this launch, so it runs
  beside your open browser and leaves your profile alone. The profile
  goes when the browser exits. Downloads go to your own download
  directory.
- It reaches the lab through `VIVARIUM_PROXY`, with names resolved at
  the proxy: lab names resolve inside the lab, and the rest goes
  straight out from the host.
- A lab name on port 443 or 80 goes where its SRV record says, if it
  has one (`_https._tcp.<name>`, `_http._tcp.<name>`). Kubernetes
  publishes one for each named Service port, so
  `https://shop.default.svc.cluster.local/` reaches a Service whose
  `https` port is 8443 (`checks.k8s-lb`). This holds for every client
  of the proxy, not only the browser.
- It trusts each root in `access/ca.pem` (the lab root, then
  `trust.roots`) from a certificate store, where their name
  constraints hold: Firefox's profile, and on
  Linux Chromium's NSS database under a home of its own. On macOS,
  Chromium trusts the keychain alone; the command prints the
  `security add-trusted-cert` line that adds the root once.
- The default browser is the `https` handler: `mimeapps.list` on Linux,
  LaunchServices on macOS. Safari takes no proxy or profile per launch,
  so a Safari default falls back to the first Chromium or Firefox on
  `PATH`.

## Give a live guest store paths

`vivarium give` puts store paths the host has, with their closure, into
a live run's guests, valid in each guest's Nix database. No system
changes and no switch: the way to run something the host built after
the guests booted, such as the programs of a manifest applied again.

```console
$ vivarium give k8s-host /nix/store/...-my-tool   # or: --out DIR; `-` reads paths from stdin
{
  "cp": [
    "/nix/store/...-my-tool",
    "/nix/store/...-vivarium-closure"
  ]
}
```

stdout is the paths new to each guest, the list of the closure among them.
`--node N` (repeatable) gives to
those guests only; the default is every guest with a Nix database. It
reads the host's store through the Nix daemon, so it runs on the host,
not in a build (`internal.give`). The paths stay until the guest stops:
the next boot sees its system's closure again. Until then a garbage
collection on the host keeps them, as it keeps everything the run uses.

## Trust a CA of your own

A cluster can bring its own CA, made before the run: its guests trust it
from their NixOS configuration, and its key arrives with the manifests.
`trust.roots` names its certificate, and the host trusts it too:

```nix
trust.roots = [ "${platformCa}/tls.crt" ];
```

The run writes it to `access/ca.pem` after the lab root, and to
`access/ca-bundle.pem`, when it starts. So `vivarium shell` and
`vivarium browser` trust it whether or not a phase asks for the lab CA.
vivarium does not constrain it. Give a CA whose key is in the Nix store
name constraints, or it signs for any public name.
