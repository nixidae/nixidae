---
name: vivarium
description: Run and debug vivarium tests (nixidae's NixOS test runner on UML, QEMU, krun and container guests) -- choose sandboxed or by-hand runs, wait with `vivarium monitor`, pause on failure and reach into live guests with `vivarium ctl` or the vivarium MCP tools, read events.jsonl. Load before running any vivarium `mkTest`/`fromNixosTest` attribute, a `.driver`, or a test suite that runs in vivarium guests (pynixd, nixkube, easykubenix and others).
---

# vivarium

A test is `mkTest`: guests (`nodes.<name>`, NixOS modules) plus phases (`async def test(vms)` files or pytest), ordered by `after`. Every test attribute has run variants; the guests are the same in each.

## Choose the run

| attribute | when |
| --- | --- |
| `nix build --file . <test>` | the verdict, as CI runs it. No network, no way in. A failure keeps its output: `nix eval --raw --file . <test>.attempt` |
| `nix run --file . <test>.driverDebug -- --out DIR` | anything that may fail: pauses at the first failure, guests stay up |
| `nix run --file . <test>.driver -- --out DIR` | by hand: runs every phase that does not depend on a failed one, then exits 1. Add `--break-on-failure` for the same pause as `driverDebug` |
| `<test>.uml` `.qemu` `.krun` `.container` | the same test on one backend |
| `<test>.qemu.unsandboxed` | the check on a builder that offers the feature `unsandboxed` (`--builders ...`): network and host as by hand, UML, QEMU and krun guests, limit 3600 s unless the test's `timeout` or `VIVARIUM_TIMEOUT` says otherwise. Never runs on a machine without that feature |

- Run a sandboxed or unsandboxed check again (a measurement): `VIVARIUM_REPEAT=<new value> nix build ...`; the same value gives the stored run back. Never `--rebuild`.
- Send a check to a builder pool: `VIVARIUM_FEATURES=<feature the pool offers>[,<more>] nix build ...`. Without it the caller's machine takes the run if it can.

- A test that pulls from the internet must run as a driver. In the sandbox it fails on DNS, which reads like a broken test.
- `--offline` makes a by-hand run match the sandbox. A sandbox failure reproduces this way; there is no way into a sandboxed run.
- Driver flags: `--break PHASE|start|failure|end`, `--only PHASE` (runs its `after` phases too, nothing after it), `-v` (every command sent), `-q` (failures and the verdict only), `--keep`, `--serial` (one phase at a time), `--hold` (an environment: guests up after the last phase), `--interactive` (a REPL before the first phase), `--kernel [GUEST=]PATH` (your own kernel, in one guest or every guest not named; MCP `start` takes `kernel` as a path or `{guest: path}`), `--cpus [GUEST=]N` / `--cpu-scale [GUEST=]S` (processors of one guest, or of every guest not named; QEMU and krun default to all host cores; MCP `start` takes `cpus`/`cpu_scale` as a number or `{guest: n}`).
- `--out` may be relative; use a new directory per run, in the scratchpad. Every file a guest writes to `/artifacts` is the caller's on the host, whichever guest user wrote it, so `rm` works.
- Never edit a phase and start a new run to test the edit. Pause and send it, or `vivarium reload` (below).

## Wait

One command, in the background, run bare: it starts the run detached (its output in `$OUT/run.log`) and exits at the first pause or at the verdict, with the monitor's codes. The guests stay up after it exits 4.

```sh
vivarium run <test> --out "$OUT" --break-on-failure --until-pause    # background
vivarium ctl --out "$OUT" continue --wait                            # after probing: next pause or verdict
```

Without the `vivarium` CLI, start the driver and the monitor together, both in the background:

```sh
nix run --file . <test>.driverDebug -- --out "$OUT" > "$OUT.log" 2>&1   # background
vivarium monitor "$OUT" --quiet                                          # background
```

- The monitor waits up to `--wait` (1800 s) for the run to start, because the driver evaluates and builds first. No `until [ -e ... ]` loop, no `sleep`. For a run `vivarium run` started, it prints each derivation as it starts building (not with `--quiet`), and exits 2 with the error if evaluating or building fails; `$OUT/build.jsonl` holds every Nix log record, build log lines included.
- Exit: 0 passed, 1 failed, 2 no verdict, 3 no run, 4 paused, 5 stopped, 6 ready, 7 refused, 8 timed out (`docs/run-output.md` says what each means). Re-arm after each `continue`, or use `ctl continue --wait`: it exits at the next pause or the verdict with the same codes.
- A limit for the whole run: the test's `timeout` (seconds), `--timeout N` by hand (MCP `start(timeout=N)`), `VIVARIUM_TIMEOUT=N` for sandboxed builds. Pauses do not count. Verdict `timed out`, exit 8, evidence kept; a phase that blocks is ended 60 s later. Keep Nix's `--option timeout` 5 minutes above it.
- `--through-pauses` runs to the verdict; without `--quiet` it also prints each phase start and pass.
- With a `nix run` driver, the driver's own exit is the other half: a build or eval failure ends the driver and the monitor then times out. Read `$OUT.log` when the driver task ends first.
- A background task exiting 0 is not a pass. Read the monitor's exit code, `status`, or `phases.json`.
- Run the monitor bare. `vivarium monitor ... | tail` or `...; echo rc=$?` makes the task exit 0 at a pause; a paused run then reads as "completed (exit code 0)".
- Name what you wait on when you stop: "waiting on the monitor for <test> (task X); then <next step>".
- Never wait on GitHub Actions. A local pass is the verdict.

## Environments

Guests that stay up after the phases, for work from the host (a cluster to `kubectl` against). `vivarium.recipes.lab.enable` names every guest `<guest>.lab.test` for the host's proxy, `vivarium.lab.names.X.ports.https = P` adds `X.lab.test` on port P, `vivarium.lab.tls = { enable; units; }` gives a lab-CA certificate in `/var/lib/vivarium/tls` (phases needing it: `after = [ "lab" ]`); `examples/web-devenv`:

```sh
vivarium up <test> [--name N] [--daemonize]   # background; exits 0 at ready with access.json on stdout, 4 if a phase failed (paused); --daemonize: own systemd user unit vivarium-N.service, outlives the caller's cgroup
vivarium shell N [-- CMD]           # $SHELL or CMD with the run's variables: KUBECONFIG, SSL_CERT_FILE, ALL_PROXY...
vivarium env N [--json]             # the same as `export` lines
vivarium browser N [--url U]        # the default browser, own profile, into the lab: proxy + lab CA; waits for it to close
vivarium logs N [-g GUEST] [-u UNIT] [-k KIND] [--grep T] [-n N] [-f]   # events as `log` shows them; any run, live or not
vivarium load N IMAGE.tar... [--node G]   # docker save / OCI tarball into every node's runtime (kind load); JSON of images per node
vivarium give N PATH... [--node G]        # host store paths + closure into live guests, valid in their Nix db; no switch; `-` reads stdin
vivarium node add N NODE [--template T] / node rm N NODE   # a worker from a Kubernetes template, joined and routed; JSON {name, ip}
vivarium ps                         # live runs (state: ready|paused|running|unanswered, environment, test, dir), then environments that are down
vivarium down N                     # 0 if every phase passed; the directory stays
vivarium rm N / vivarium clean      # delete one stopped environment / every one
```

- An environment's directory is `<platformdirs state>/vivarium/envs/<name>` (`~/.local/state/...` on Linux); the name is the test's `name` unless `--name`. `up` refuses a name that is up. `--out "$OUT"` instead of a name still works for `up`, `down`, `env` and `shell`.
- `shell`/`env` ask the live run for its variables (`ctl env`; a phase adds with `await vms.export(NAME, VALUE)`). With the router's SOCKS proxy they set `ALL_PROXY`/`HTTPS_PROXY`/`HTTP_PROXY` and put `unproxy` first on PATH: `nix`, `pynix`, `vivarium` skip the proxy by themselves, `unproxy CMD` any other. `--no-proxy` leaves all that out.
- A named environment keeps `vivarium.persist = [ paths ]` per guest (bind mounts of one store, `envs/<name>/disks/<guest>`; root stays fresh) and `state.json` across runs: `vms.state` (a phase's own JSON keys) and `vms.previous` (each phase's state in the last run with a verdict). `vms.skip(reason)` ends a phase as `unneeded`: answered, the run can pass. Empty and unwritten in every other run. A Kubernetes node: `services.vivarium-k8s.persist = true`; `bring_up` then resumes the kept cluster (no `kubeadm init`/`join`; a worker without `persist` rejoins; a Node no guest is gets deleted) and refuses one from another kubeadm config (`vivarium rm`). `checks.k8s-host` keeps its cluster; `checks.k8s-kept` runs one twice. A store stays with its backend kind (disk, or a directory for container).

- `up` is `run --hold` detached; the runner's `--hold` (MCP `start(hold=True)`) pauses at `ready` after the last phase passes. `ctl stop` at ready ends the run with its verdict (exit 0), not `stopped`.
- Way in, written before boot: `$OUT/access.json` (each guest's ssh and forwards), `ssh -F $OUT/ssh_config <guest>` (root, by the run's key `$OUT/access/ssh_key`, no password unless `vivarium.sshPasswordLogin`; only a guest whose `vivarium.inbound` lists `{ guest = config.vivarium.sshPort; }`), `$OUT/access/` (what phases write via `vms.access`; `bring_up` writes `access/kubeconfig`).
- A host port reaches only `vivarium.inbound`, plus what `vivarium switch` or `await vm.open_inbound(N)` opens later; `{ guest = N; }` (no `host`) takes any free port, named in `access.json` and `vm.reachable(N, protocol)`. A fixed `host` another process holds fails the boot; `--random-ports` (MCP `start`'s default, every sandboxed check) binds any free port. `ctl`, `switch`, `reload` work at ready as at a pause; `continue` at ready runs what a reload added and holds again; only `stop` ends it.
- Plain Nix: `nix run --file . <test>.up -- --out DIR`, in the foreground.
- `checks.k8s-host`: a one-node cluster, ready to `up`.
- Several control planes (`role = "control-plane"` on more than one node) need `router.enable = true`: the router balances the API endpoint, `10.0.2.4:6443` (`controlPlaneEndpoint`), over every `/readyz` that answers; `access/kubeconfig` goes through the router. `persist` is the same on every control plane. `checks.k8s-ha`.
- Several clusters in one run: `services.vivarium-k8s.cluster = "east"` per node (default `kubernetes`, also kubeadm's `clusterName`). One `bring_up(vms, cp_name=..., cluster=...)` per cluster, in phases whose `nodes` are that cluster's (they run at once). Host: `access/<cluster>/kubeconfig`, context and user named after the cluster, `KUBECONFIG` lists all. Several control planes and `loadBalancer` take one cluster per run. `checks.k8s-clusters`.
- A template with `services.vivarium-k8s.enable` (a worker, `vivarium.lan.network`, the segment's `instanceAddresses`) is a node added at run time: `node add` / `vivarium_k8s.add_node(vms, template, name)`, `remove_node`. Behind the run's router like every node, so several control planes and `loadBalancer` take one (Node label `vivarium.dev/uplink-address`); no `persistentVolumes` or `persist`. A resumed environment deletes its Node. `checks.k8s-add`.
- The API from a phase: `api = await vivarium_k8s.cluster(vms)` after `bring_up` (`cluster(vms, "east")` with several), a kr8s client on the host. With it: `apply_all(api, yaml_text)`, `apply`, `delete(obj, cp)`, `find(Pod, name, api)`, `listed(Pod, api, ...)`, `raw(obj)`, `wait_for_pods(api, cp, "app=web", namespace="default")`, `wait_for_pod(api, cp, name)`, `wait_for_condition(obj, "Ready", cp)`, `wait_rolled_out`, `run_in(pod, *argv)`, `logs(pod)`, `drain`. `until(what, check, timeout, cp)` waits out an API server that gives no answer; its `check` returns `(done, evidence)`, unlike `Machine.until`'s. `wait_for_pods` defaults to `kube-system`. No `kubectl` text parsing.

## At a pause

`vivarium` is on PATH in the dev shell of each project that runs vivarium tests (`packages.vivarium`, built on huggorm). The run also prints absolute command lines at start and at each pause, and `$OUT/run.json` holds them, with the test's name, guests, phases and spec. A run the `vivarium` CLI started prints `vivarium` lines; a `nix run` driver prints its runner's path. Never scrape `$OUT.log` for them.

```sh
vivarium ctl --out "$OUT" state
vivarium ctl --out "$OUT" exec 'print((await one.succeed("systemctl --failed")).stdout)'
vivarium ctl --out "$OUT" exec - < probe.py
vivarium ctl --out "$OUT" inject ./tests/check.py        # a file's async def test(vms), read fresh
vivarium ctl --out "$OUT" pytest ./tests/guest -- -k etcd
vivarium ctl --out "$OUT" run check                       # a declared phase
vivarium ctl --out "$OUT" continue
vivarium ctl --out "$OUT" continue --wait                # then wait: exit 4 at the next pause, else the verdict
vivarium ctl --out "$OUT" watch                          # progress, pauses, verdict: one line each, to the end
vivarium ctl --out "$OUT" stop                           # end it here, guests down
```

- `exec`: Python on the host, top-level await; `vms`, `session`, `anyio` and each guest by name in scope; names persist between calls. `exec` and `inject` print the code's output as it comes, and `pytest` one line per case as it ends (`--json`: the whole reply at the end). `exec`, `inject`, `state` and `stop` also work while phases run; `pytest`, `run`, `continue` need a pause.
- Loop: read the failure, probe with `exec`, edit the test file, `inject`/`pytest` again, repeat until it passes, then `continue`.
- `inject` reads the phase file fresh, but a helper module on the test's `pythonPath` stays the store copy the run imported. To test an edited helper, name its working-tree directory: `vivarium ctl --out "$OUT" inject ./phases/x.py --reload ./lib` (repeatable; `pytest` takes it too). The directory goes first on `sys.path`, and the modules it provides are dropped.
- A run started by `vivarium run <attr>` also prints `vivarium reload --out O`: evaluate the test again and give the paused run its edited phases (scripts, pytest specs, `after`, `nodes`, settings), guests kept. Then `ctl run <phase>` or `continue`. Refused if a guest, template or segment changed. A phase that ran keeps its verdict until run again.
- A run started by `vivarium run <attr>` also prints a `switch` line (`vivarium switch --out O --node N --module ./module.nix`; the attribute comes from `run.json`): edit a NixOS module, switch one guest to it, no new run. A `nix run` driver prints none.
- `ctl stop` ends the run, paused or running: guests down, exit 5, verdict `stopped`. It returns once the run has exited. Never kill the driver by pid or pattern.
- `ctl state` prints `paused before <phase>` (or `running`), then `phase\tstate`, with the first line of the error on a failed phase. `ctl --json <op>` prints the whole reply as one JSON object: `pause`, `state`, `errors` (full text).
- Do not pipe `ctl` into `tail`/`head`: an error goes to stderr with exit 1 (it ran and failed), 3 (no run) or 7 (refused), and the pipe hides both.
- Guest helpers: `succeed`, `execute`, `fail` (each returns a `CommandResult`: `returncode`, `stdout`, `stderr`), `wait_until_succeeds`/`wait_until_fails(cmd, timeout)`, `until(what, check, timeout, evidence=)` (async check returns a value, or `None` for not yet), `never(what, check, timeout)`, `vms.until(what, check(vm), timeout, machines=)`: no hand-written retry loops. `system_state(timeout)` (the boot ended: the init's word and what failed; systemd or dinit), `switch_to(name)`, `reboot()` (QEMU and krun; returns once it is up again, raises if it is not), `power_off()`, `crash()`.
- Guest functions, in groups. Prefer one to a command wherever it exists: not `systemctl`, `cat`, `test -e`, a heredoc, `ip ... | grep`, `ping`, `curl`, `kill`, `ps` or `chmod` through `succeed`.
  - `vm.units`: `state(unit)`, `info(unit)`, `find(pattern)`, `main_pid(unit)`, `messages(unit, regex, since=, invocation=)` (a list, for a test), `wait_message(unit, regex, since=)` (the first match, one already in the journal included), `journal(unit, lines)` (text, for a person), `wait(unit)` (active, not yet listening unless `Type=notify`: then `net.wait_listening`), `start`/`stop`/`restart`/`reload(unit, wait=60)` (as `systemctl`; without `wait=` they return once queued), `run(unit, [argv], env=, cwd=, user=, output=)` (as `systemd-run --collect`, no shell), `kill(unit, signal.SIGTERM)` (a `signal.Signals`, not an int), `daemon_reload()`, `wait_ended(unit)` (`inactive` or `failed`), `failed()` (names), `wait_no_jobs()` (the job queue is empty).
  - `vm.files`, as root: `exists`, `stat(path, follow=)`, `wait(path, FileKind.SOCKET)`, `read_text`/`read_bytes`, `write_text`/`write_bytes(path, data, mode=0o644, parents=0o755)` (whole or not at all, content in no event), `append_text`, `write_kernel` (`/proc`, `/sys`), `read_link`, `resolve`, `names(dir)`, `make_directory`, `remove(path, recursive=)`, `rename`, `copy(source, target)` (file or tree, owner-writable, also from the store), `link(path, target)` (`ln -sfn`), `set_mode`, `set_owner(path, user, group, recursive=)`, `find(dir, "*.log", kind=, depth=)`, `mounts()`, `mount(path)`. Under 256 MiB: a larger file breaks the agent's connection for good; use `/artifacts`.
  - `vm.net`: `devices()`, `device(name)`, `addresses(device, family=)`, `wait_address(address, device)`, `routes(target, table=, vrf=)`, `route_to(address)`, `set_route`/`remove_route`, `listening()`, `wait_listening(port)`, `connections(port)` (open TCP ones, a count), `unix_sockets(path)` (`listening`, `pids`), `lookup(name)`, `ping(address, count)` (raises with no answer), `answers(address)` (a bool), `wait_answers`, `wait_silent`; the ping options are `size=`, `device=`, `fragment=False`. From the guest, no `curl`: `http(url, method=, headers=, body=, unix=, roots=)` (`status`, `headers`, `body` bytes, whatever the status; no answer raises), `wait_http(url, status=200)`, `exchange(address, port, data, udp=, device=)` (raw TCP until the peer closes, or one datagram).
  - `vm.proc`: `find(name, command=, parent=)` (`pid`, `ppid`, `name`, `cmdline`, `argv`), `count(text)`, `alive(pid)` (a zombie is not), `wait_gone(pid)`, `signal(pid, signal.SIGSTOP)`, `environment(pid)`, `program(pid)`.
  - `vm.memory`: `info()` (`/proc/meminfo`, KiB), `counters()` (`/proc/vmstat`: `oom_kill`, `pswpout`), `host_kib()` (what the guest costs the host; not a coroutine), `drop_caches()`, `shrink("256M")`/`grow("256M")` (UML and QEMU: `can_resize`; `drop_caches` first).
  - `vm.screen`, a QEMU guest with `vivarium.display.enable`: `wait(regex, timeout)` and `find(regex)` (OCR; where the text is), `text()`, `screenshot(name)` (host path), `shot(name, max_edge=1280 or scale= , region=(left, top, width, height))` (a small picture: `.path`, `.view`, `.at(x, y)` gives screen pixels, `.tap(x, y)`, `.click(x, y)`: look at this one, never a full-size one that your client scales), `send_chars("text\n")`, `send_key("ctrl-alt-f2")`, `click(x, y, button=, count=)`, `click_text(regex)`, `drag`, `scroll`, `move`, `press`, `release`, `size`. `vivarium.display.{width,height,ppi}` in Nix: `ppi` sets only the size the guest reads (whole centimetres in `wl_output`). `vivarium.display.gpu = true` draws on the host's GPU (virgl; by hand only, no sandbox has `/dev/dri`) and needs `vivarium.display.capture = [ command ]`: the guest's command that writes the screen as PPM to its last argument, for every picture and OCR.
  - `vm.touch`, with `vivarium.display.touch` too (no pointer then, unless `vivarium.display.pointer = true`): `tap(x, y, count=)`, `long_press(x, y, seconds=)`, `swipe(start, end, seconds=, press=, rest=)` (`rest`: no fling; `press`: pick up and drag), `pinch(center, start, end, turn=)` (pixels between two fingers), `tap_text(regex)`, `async with vm.touch.hand() as hand` (`place(*points)`, `move({finger: point})`, `lift()`).
  - `vm.mouse`, with `vivarium.display.mouse` too (never beside `touch`; the absolute pointer stays): `move(dx, dy, seconds=)`, `click(button, count=)`, `press`, `release`, `scroll(clicks)`. Distances, which the guest may accelerate; aim with `vm.screen.click(x, y)` unless the relative mouse is what the test is about.
  - `vm.motion`, with `vivarium.sensors.accelerometer` (QEMU; HID sensor, IIO, `iio-sensor-proxy`): `turn("left-up")` (`normal`, `right-up`, `bottom-up`), `accelerate(x, y, z)` in g. After a turn every picture, OCR box, `size`, region, tap, swipe and click (MCP tools too) is as the person holding the device sees it: nothing to convert. Picture on its side: the desktop did not follow. A `view` or `shot` from before the turn is refused: take a new one. `vm.screen.turn("left-up")`: the same view with no sensor, for a desktop told to turn a monitor. With `vivarium.sensors.proximity`: `near()`, `away()` (`ProximityNear`, up to 0.7 s later, only while a client claims it).
  - `vm.battery`, with `vivarium.sensors.battery` (QEMU; the kernel's `test_power`, UPower): `level(percent)`, `plug("usb"|"ac", charging=True)`, `unplug()`. Starts at 80, unplugged; a level stays until the next call. At 2 percent UPower puts the guest to sleep (`services.upower.percentageAction`).
- A dinix guest refuses `vm.units`; a console guest (RouterOS, SONiC) has no agent and refuses every group: `execute`/`succeed`/`fail` without `env=`, the waits built on them, `wait_for_console_text`; plain-pytest guests (`RemoteMachine`) have the groups and `vivarium.remote.CALLS`: no `system_state`, `reboot`, `power_off`, `crash`, `link`, `open_inbound`, and of `screen` no `screenshot`, `shot`, `read`, `find`, `wait`, `click_text`, of `touch` no `hand`, `tap_text`.
- Links: `await vms.segment("core").cut("leaf1")` / `.restore(...)` drops a member's frames on the host, carrier up; `.capture()` writes `<out>/pcap/core.pcap` (`segments.core.capture = true`: from boot). Only a hub segment (`segments.core.hub = true`, or three members); no `nft` or `tcpdump` in the guest. By hand: `vivarium ctl --out "$OUT" segment core cut leaf1`.
- Slow, long links: `vivarium.uplink.link = { delay = "20ms"; jitter; loss = "1%"; rate = "20mbit"; limit; send.rate = "5mbit"; receive.delay = "30ms"; }` (`send`/`receive`: one direction as the guest sees it; the router shapes the guest's port, both directions), `vivarium.lan.link` / `interfaces.<name>.link` (the guest shapes its own device). Round trip adds 2x each end's delay. Frames wait in the shaping guest's RAM: raise the router's `vivarium.memory` for long fast links; TCP speed over a long link is the guests' `tcp_rmem`/`tcp_wmem`; `rate` with MTU 65000 is coarse, set 1500; with a `rate`, frames wait at most `buffer` (100ms, then drop; `"2s"` is bufferbloat), without one `limit` is 100000. At run time, from a phase or `ctl exec`: `await vms.link("b").set(Link(delay="200ms", send=Direction(rate="1mbit")))` (the whole cable; `from vivarium_runner import Link, Direction`), `vms.link("c", "vec1")`, `.reset()` back to Nix's; the router need not be in the phase; drops queued frames. `checks.link`.

## MCP

The `vivarium` server (`vivarium-mcp`) does the same through tools: `start(attr, file, env, breaks, break_on_failure, only, hold)`, `attach(out)`, `state`, `exec`, `inject`, `run_pytest`, `run_phase`, `resume`, `segment`, `switch`, `reload`, `screenshot`, `tap`, `swipe`, `click`, `events`, `runs`, `stop`.

- `screenshot` returns the image and its `view`; `tap`, `swipe`, `click` take coordinates in that image plus the `view`, and return the screen after them.

- `start` takes `attr` (with `file`, the directory or file to evaluate) or `spec`, never `file` alone. It runs with `--break-on-failure`.
- Every tool takes a run's id or its `--out`: a run from `vivarium up`, the pytest plugin or a shell is attached at first use and never stopped by the server. `runs` lists every run up on this host.
- `start` returns `monitor`: run it with the Monitor tool or in the background, exactly as above.
- The `vivarium-runs` mod (`share/claude-plugins/vivarium-runs`, if loaded) shows each run in a pane with Continue and Stop; it follows `start` and `vivarium run --out <literal>` by itself, `/vivarium-runs <out>` any other.
- An `events` reply holds about 40k characters: the newest matches that fit, and `dropped` counts the rest. Pass `kind`, `machine`, `phase` or `contains`, and a small `limit`.
- A long text in a reply or a channel event keeps its head and tail, and names the file that holds all of it (`<out>/mcp/`, `events.jsonl`, `phases.json`).

## Evidence

In `--out` (by hand) or `result/` / `.attempt` (sandboxed):

| file | holds |
| --- | --- |
| `run.json` | written before the first guest boots: `vivarium` (the CLI), `socket`, `pid`, `commands` |
| `events.jsonl` | every event, with `kind`, `machine`, `phase`, `seconds`. Query with `jq`, not grep |
| `phases.json` | each phase's state, a failed one's error, an `unneeded` one's reason; why one was skipped is in its `phase_finished` event (`.data.reason`) |
| `console/<guest>.log` | one guest's console |
| `log` | everything, readable |
| `report.json` | where the time went: `.slowest`, `.by_command` |
| `artifacts/<guest>/` | what the guest wrote to `/artifacts`, including `journal.jsonl` |

```sh
jq -r 'select(.kind=="phase_finished") | "\(.phase)\t\(.data.state)"' "$OUT/events.jsonl"
jq -c 'select(.kind=="journal" and .data.priority <= 3)' "$OUT/events.jsonl"
jq -c 'select(.kind=="case" and .data.outcome=="failed") | .text' "$OUT/events.jsonl"
```

## Traps

- "this host cannot run the guests; nothing booted" lists each missing host need with its fix (`vivarium.needs`, plus the container probe). Fix the host; the test is not at fault.
- `vivarium.memory` below ~192M runs the guest out of memory. The agent protects itself from the OOM killer, so a command or a service dies instead.
- A guest agent failure surfaces as an exception from `vm.execute`; the traceback is in `await vm.units.journal("vivarium-agent")`.
- Writes to `/nix/store` in a guest vanish at poweroff, by design.
- A run cleans up however it ends, SIGKILL included. A guest process (QEMU, libkrun, UML) left after the run ended is a vivarium bug worth an issue.
- The working copy reaches a run only through Nix: in a jj repository a new file needs a jj command first.
