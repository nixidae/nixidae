# Write the phases

A phase is a Python file with one coroutine, `test(vms)`. `vms` holds the
guests. This page shows what a phase does most often;
[](../python-api.md) lists every method.

## Run a command in a guest

```python
done = await vm.succeed("nft --json list ruleset")  # raises unless it exits 0
rules = json.loads(done.stdout)
done = await vm.execute("nginx -t")  # an exit code never raises
valid = done.returncode == 0
await vm.fail("nft list table inet old")  # raises if it exits 0
```

Each returns a `CommandResult`: `returncode`, `stdout` and `stderr`. Each
stream loses its trailing newlines. A warning on stderr does not break a
parser of stdout. To read the two streams as one text, put `2>&1` in the
command and read `stdout`.

For files, units, processes, ports, addresses, routes and pings, use the methods
below and not a command. They return data, so nothing parses text.

## Read and write a guest's files

```python
if await vm.files.exists("/var/lib/web/ready"):
    config = json.loads(await vm.files.read_text("/var/lib/web/config.json"))
await vm.files.write_text("/run/web/token", token, mode=0o600)
image = await vm.files.read_bytes("/var/lib/web/logo.png")
await vm.files.write_bytes("/var/lib/web/copy.png", image)
```

- A write makes the directories that are missing. It replaces the file in
  one step, so a service that waits for the file never reads half of it.
- No event holds what a file contains, so a secret can go this way. The text
  of a command is in `events.jsonl`.
- The agent writes as root, with mode `0o644` unless you give `mode=`. A file
  that was there loses its owner and mode. For another owner, call `set_owner`
  after the write.
- A file that is not there raises `MachineError` when you read it.
- Write to `/proc` and `/sys` with `write_kernel`: nothing can make the
  temporary file there that a write starts with.
- `stat`, `names`, `read_link`, `resolve`, `make_directory`, `append_text`,
  `rename`, `remove` and `mounts` do what `stat`, `ls`, `readlink`, `mkdir -p`,
  `>>`, `mv`, `rm` and `findmnt` do, and return typed results.
- `await vm.files.wait("/run/web.sock", FileKind.SOCKET)` waits for a path.
- `copy` copies a file or a whole directory, and its owner can write the copy,
  also when the source is a store path. `link` makes or moves a symlink,
  `set_mode` and `set_owner` do what `chmod` and `chown` do, and `find` gives
  the paths below a directory by name, kind and depth.

Each call holds the whole file in memory. A file of 256 MiB or more breaks the
connection to the agent, and no later call reaches the guest. For a large file,
use `/artifacts` in the guest: it is the host directory `vm.artifacts`.

## Start, stop and restart a service

```python
await vm.files.write_text("/run/systemd/system/web.service.d/debug.conf", "[Service]\nEnvironment=DEBUG=1\n")
await vm.units.daemon_reload()  # systemd reads the unit files again

before = await vm.units.main_pid("web")
await vm.units.restart("web")


async def restarted() -> bool | None:
    return True if await vm.units.main_pid("web") not in (0, before) else None


await vm.until("a new process of web", restarted, 30)
await vm.units.wait("web")

await vm.units.kill("web", signal.SIGKILL)  # every process of the unit

await vm.units.stop("web", wait=60)  # until the stop is done, at most 60 s
await vm.units.run("sink", ["socat", "-u", "TCP-LISTEN:7777,fork", "OPEN:/dev/null"])
```

- `start`, `stop`, `restart` and `reload` return when systemd has queued the job,
  as `systemctl --no-block` does. The job is not done yet.
- With `wait=60` they return when the job is done, as `systemctl` does, and
  raise if it failed or takes longer than 60 seconds.
- Without `wait=`: after a start, use `units.wait`. After a restart, wait for a
  new `main_pid` first: the old process can still be active.
- A `Type=oneshot` service without `RemainAfterExit=` is never `active`, so
  `units.wait` waits until its timeout and raises. Use
  `units.start("web-setup", wait=60)`, which returns when the service has ended.
- `run` starts a program as a service that needs no unit file, as `systemd-run`
  does. No shell reads its arguments. `stop` ends it.
- `state` gives one word, such as `active` or `failed`. `info` gives every
  property that `systemctl show` prints. `find("web*")` gives the loaded units
  that match, and `journal("web")` the end of a unit's log.
  `messages("web", "listening on")` returns the messages a regular
  expression matches. `wait_message` returns the first one, and waits when there is
  none yet. A message from before the call counts too: after a restart, give `since=`,
  a Unix time on the guest's clock.
- After `kill`, systemd applies the unit's `Restart=`.
- `wait_ended` waits until a unit runs no more, and returns `inactive` or
  `failed`. `failed` gives the names of the failed units. `wait_no_jobs` waits until
  systemd has nothing left to start or stop, for after a command that queues
  jobs and does not wait.
- A guest that does not run systemd refuses these calls: see
  [](other-systems.md#know-which-calls-a-guest-answers).

## Look at a guest's processes

```python
assert await vm.proc.count("nix-daemon") == 0  # in the name or the command line
[server] = await vm.proc.find("postgres", parent=1)
print(server["argv"], await vm.proc.environment(server["pid"]))

await vm.proc.signal(server["pid"], signal.SIGSTOP)  # one process, not a unit
await vm.proc.signal(server["pid"], signal.SIGKILL)
await vm.proc.wait_gone(server["pid"], 30)
```

- `find` takes the whole name, a part of the command line, or the parent's pid.
  With none of them it gives every process.
- `alive` is `False` for a process that exited and waits for its parent.
- `signal` raises when the process is gone. For every process of a service, use
  `units.kill`.
- `cpus` gives the number of processors. `pressure("cpu")` tells how long
  processes wait for one: `(await vm.proc.pressure("cpu"))["some"]["avg10"]` is the
  percentage of the last 10 seconds. `"io"` and `"memory"` work too. A container
  guest gives the figures of its host.

## Look at a guest's network

```python
await vm.net.wait_address("10.0.0.2", "vec1")  # until the guest can use it
[route] = await vm.net.routes("10.9.0.0/24")
print([hop["gateway"] for hop in route["nexthops"]])

await vm.net.ping("10.0.0.1")  # raises when nothing answers
if await vm.net.answers("10.0.0.9"):  # True or False
    raise AssertionError("a removed peer answers")
await vm.net.wait_silent("10.0.0.1", 30)  # until it stops
```

- `devices`, `device` and `addresses` give the name, MAC, MTU, state and
  addresses of a network device. An IPv6 address is `tentative` until the kernel
  has checked that no other host has it, and `wait_address` waits for that.
- `routes` takes a prefix, `table=` or `vrf=`. `route_to` gives the route the
  guest uses for one address. `set_route` and `remove_route` change one.
- `answers` is `False` for silence and for a peer with no route to it. A wrong
  option raises.
- `lookup` asks the guest's own resolver. `listening` gives the TCP ports that
  something listens on, and `wait_listening` waits for one.
- `connections(5432)` counts the open TCP connections to a port of the guest.
  `unix_sockets` gives who holds a Unix socket, and which one listens.

A request goes out from the guest, with no `curl` in it:

```python
page = await vm.net.wait_http("http://127.0.0.1:8080/ready", timeout=60)  # until it answers 200
answer = await vm.net.http("http://10.0.0.1/jobs", method="POST", body=b"{}")
print(answer["status"], answer["headers"], json.loads(answer["body"]))

banner = await vm.net.exchange("10.0.0.1", 25, timeout=5)  # plain TCP; udp=True for a datagram
```

- `http` returns the answer whatever its status, follows no redirect and reads
  no proxy variable. `unix=` asks a Unix socket, and `roots=` trusts the
  certificates you give it alone.
- A server that does not answer, or a certificate that is not trusted, raises.
- `exchange` returns all that a TCP peer sends until it closes.

## Wait for a guest's state

Do not write a retry loop in a phase. Each `Machine` has these:

```python
await vm.units.wait("nginx")  # until systemd says it is active
await vm.net.wait_listening(443)  # until something listens there
await vm.net.wait_http("http://127.0.0.1/")  # until it answers 200
await vm.net.wait_answers("10.0.0.1", 90)  # until it answers a ping
await vm.wait_until_succeeds("nft list table inet web", 90)  # until it exits 0
await vm.wait_until_fails("nft list table inet web", 90)  # until it exits non-zero


async def up() -> dict[str, Any] | None:  # None: not yet
    peers = json.loads((await vm.succeed("vtysh -c 'show bgp summary json'")).stdout)
    return peers if all(p["state"] == "Established" for p in peers["peers"].values()) else None


peers = await vm.until("BGP up", up, 90)  # the first answer that is not None
await vm.never("a route back", route_back, 10)  # fails if it is not None within 10 s
await vms.until("BGP up", lambda vm: up_on(vm), 90)  # every guest at once
```

- `units.wait` returns the moment the unit is active. Most services are
  active before they listen: only `Type=notify` says when it is ready. Wait
  for the port before you connect. A server that listens can still be loading:
  `net.wait_http` waits for its answer.
- `until` returns the first answer that is not `None`. `False` and `{}`
  are answers.
- At the timeout, `until` raises `MachineError`. Pass `evidence=` (an
  async function that returns text), and the error holds what it says.
- `never` always takes its whole timeout when it passes.
- A command past its own timeout raises `GuestTimeout`, a `MachineError`.
  The guest kills the command's process group, children included.
  `wait_until_succeeds` counts the attempt as failed and goes on.
  `wait_until_fails` raises it: a command that timed out did not exit.
- `vms.until` takes a check that gets the guest. `machines=` limits it to
  some guests. Its error names each guest that did not come good.
- Each wait is one step in `report.json`.

## Order the phases

```nix
phases.cluster = { script = ./cluster.py; after = [ "boot" ]; };
phases.check = { script = ./check.py; after = [ "cluster" ]; };
```

A phase whose `after` failed is **skipped**, and a phase that depends on
nothing still runs. So one run tells you about every independent failure
and not only about the first one.

A run with a skipped phase fails: nobody knows what that phase would
have done.

An `after` that names a phase the test does not have is an evaluation
error.

Phases that name different guests in `nodes` run at the same time. A
phase with no `nodes` holds every guest.

## Run a phase whatever failed

`after` means two things: run later, and do not run if that phase failed.
A phase that collects evidence wants only the first:

```nix
phases.evidence = {
  script = ./collect.py;
  after = [ "check" ];
  always = true;
};
```

The phase also runs when `check` was skipped, because `boot` failed for example. A
failure does not pass on through such a phase: a phase after it still runs.

## Limit a phase's time

```nix
phases.cluster = {
  script = ./cluster.py;
  after = [ "boot" ];
  timeout = 600;
};
```

At 600 seconds the phase fails with `PhaseTimeout`, and what runs after
it is skipped. In a pytest phase the running test fails and no other test
starts. An async fixture's teardown still runs, with no limit. Without
`timeout` a phase has no limit.

## Use pytest for a phase

A phase can be a directory of pytest tests instead of a script:

```nix
phases.cases = {
  pytest.tests = ./tests/guest;
  after = [ "boot" ];
};
```

```python
# tests/guest/test_web.py
from vivarium_runner import Machine


async def test_answers(web: Machine) -> None:
    await web.succeed("curl --fail localhost")
```

Each guest is a fixture by its name, and `vms` is all of them. Each test
is a case of its own in `junit.xml`. Words after `--` on the command line
go to pytest: `-- -k answers`. To start guests from a `pytest` that you
run yourself, see [](pytest.md).

## Use a recipe

A recipe is a module. It brings a phase, the guest configuration that
phase needs, and the knobs it reads. One line enables it, and you override
any part of it as an option.

```nix
vivarium.recipes.boot.enable = false;           # off
phases.boot.script = ./my-own-boot.py;     # replaced
```

`boot` is on by default: it waits for every guest to reach a running
system and names the failed units when one does not. A guest gets
`vivarium.startupTimeout` seconds for it, 180 by default. After that the
phase fails and names the units that still start.

`suites` runs pytest inside a guest, one phase per suite:

```nix
vivarium.recipes.suites.unit = {
  tests = "tests/unit";
  directory = "/work";
  user = "tester";
  after = [ "prepare" ];
};
```

The suite's JUnit becomes cases of the run, its output goes to
`artifacts/<guest>/unit.log`, and `vivarium run ... -- -k name` reaches
its pytest. Suites on different guests run at the same time.

No recipe collects the journal: every guest streams it to the host
while it runs (`vivarium.journal`, on by default), so it survives a
guest that is killed, and each entry is an event in `events.jsonl`
with its machine, unit, phase and pytest test.

`cache` adds a guest that serves the run's store paths to the others.
`kubernetes` makes guests into [cluster nodes](clusters.md), and `lab`
gives them [names and HTTPS](environments.md#reach-guests-by-name-over-https).
[](../test-options.md) lists the options of each.

## Give a run a value from outside

A knob is a value that the caller of a run sets in the environment:

```nix
knobs.selection = {
  env = "VIVARIUM_SELECTION";
  default = "every-case";
};
```

```console
$ VIVARIUM_SELECTION=just-mounts nix run --file . mine.driver -- --out ./out
```

A phase reads `vms.knobs["selection"]` and passes it on, for
example with `succeed(cmd, env={...})`. Nothing in a guest's environment
carries it unless a phase passes it on.

Nix resolves a knob when it evaluates, so a knob can change what is
built: a phase order, a guest's memory, an image. A run with another value
is another derivation. Pure evaluation reads no environment, so there a
knob has its default.

The run prints each knob, its value and where the value came from before
anything boots, so a misspelled variable shows.

## Switch a guest to another configuration

Declare each configuration on the node. Each one is the node plus a
module:

```nix
nodes.one.vivarium.configurations.two = {
  services.nginx.enable = true;
};
```

A phase switches the running guest, as `nixos-rebuild` does:

```python
await vms.one.switch_to("two")  # switch: profile, then activate
await vms.one.switch_to("two", "test")  # activate only
await vms.one.switch_to()  # back to the booted system
done = await vms.one.switch_to("two", check=False)  # done.returncode 4: a unit failed
```

Host Nix evaluates each configuration. The guest has no nixpkgs.

`await vms.one.reboot()` reboots a QEMU or krun guest and returns when it
is up again. It comes back on the system of its last `switch` or `boot`
(`checks.reboot`). A UML or container guest cannot reboot: the call
fails. `await vms.one.power_off()` powers a guest off for good.

## Use a guest's screen

Give the guest a screen. It must be a QEMU guest:

```nix
nodes.desk = {
  vivarium.backend = "qemu";
  vivarium.display.enable = true;   # 1024x768; set width and height to change it
};
```

Then, in a phase or through `exec`:

```python
await desk.screen.wait(r"login:")  # OCR; returns where the text is
await desk.screen.send_chars("root\n")  # types on a US layout
await desk.screen.send_key("ctrl-alt-f2")  # QEMU's sendkey names
await desk.screen.click_text(r"^OK$")  # waits for it, clicks its middle
await desk.screen.click(512, 384, button="right")  # pixels from the top left
await desk.screen.drag((10, 10), (300, 200))
path = await desk.screen.screenshot("after-login")  # a PNG in artifacts/desk/screenshots/
```

An AI agent pays for each pixel, and a client that makes a large picture
smaller moves every coordinate the agent reads in it. `shot` makes the picture
small first, and takes coordinates in that picture:

```python
shot = await phone.screen.shot(max_edge=1280)  # or scale=0.5
await shot.tap(147, 960)  # what the picture shows there; `click` for a pointer
await phone.touch.swipe(shot.at(147, 960), shot.at(147, 200))  # `at` gives screen pixels
await phone.screen.shot(region=(0, 2000, 1080, 340))  # a part at full size, for small text
```

The MCP server's `screenshot(run, machine)` returns such a picture and its
`view`. `tap`, `swipe` and `click` take coordinates with that `view`, and return
the screen after them. The rest goes through `exec`.

A phone has a touchscreen and no pointer. `vivarium.display.touch = true` gives
the guest one, for ten fingers:

```python
await phone.touch.tap(540, 1200)  # count=2 is a double tap
await phone.touch.long_press(540, 1200)
await phone.touch.swipe((540, 2000), (540, 400))  # lifts while it moves: a list flings on
await phone.touch.swipe((540, 2000), (540, 400), rest=0.3)  # holds still first: the list stays
await phone.touch.swipe((200, 900), (800, 900), press=0.8)  # picks something up and drags it
await phone.touch.pinch((540, 1170), 200, 800)  # zooms in; turn=90 rotates too
await phone.touch.tap_text(r"^Settings$")
async with phone.touch.hand() as hand:  # free fingers, all lifted at the end
    thumb, index = await hand.place((200, 900), (400, 700))
    await hand.move({index: (500, 600)})
```

A gesture takes its real time, because a guest tells a tap from a long press by
time. A desktop with both devices sets `vivarium.display.pointer = true` too.

`vm.screen` puts the pointer on a pixel, which is what a test wants most of the
time. A mouse on a desk only tells how far it moved, and a compositor handles
that in other code. `vivarium.display.mouse = true` gives the guest such a mouse
too:

```python
await desk.mouse.move(-10_000, -10_000)  # into the corner: now the pointer's place is known
await desk.mouse.move(400, 250, seconds=0.3)  # distances; the guest may accelerate them
await desk.mouse.click()  # where the pointer is; "right", count=2
await desk.mouse.scroll(3)  # down
```

A guest has a touchscreen or this mouse, not both.

A phone also turns. `vivarium.sensors.accelerometer = true` gives a QEMU guest an
accelerometer, and `vm.motion` says how the device is held:

```python
await phone.motion.turn("left-up")  # its left edge is up; also right-up, bottom-up, normal
await phone.touch.tap_text(r"^Settings$")
shot = await phone.screen.shot(max_edge=1280)  # wide now
await phone.touch.swipe((1170, 900), (1170, 200))  # up, for the person who holds it
await phone.motion.accelerate(0, 0, -1)  # in g; this one lies face down
```

It is a HID sensor that the guest's own kernel drives, and `iio-sensor-proxy`
tells the desktop, which turns its picture on the panel. The pictures, `size` and
every coordinate of `vm.screen` and `vm.touch` are what the person who holds the
device sees. So a desktop that did not turn lies on its side in them, and OCR
reads nothing there. A picture from before the turn no longer takes a tap.

`vm.screen.turn("left-up")` looks at the screen that way with no sensor, for a
desktop that is told to turn a monitor.

`vivarium.sensors.proximity = true` gives the guest the sensor that a phone has
beside its earpiece. `iio-sensor-proxy` reads it only while a client claims it:

```python
await phone.motion.near()  # against an ear, until the next call
await phone.motion.away()  # a guest boots so
```

`checks.motion` proves all of this.

`vivarium.sensors.battery = true` gives a QEMU guest a battery and a charger, and
`vm.battery` sets them. The kernel's own test driver makes them, and UPower
tells the desktop:

```python
await phone.battery.level(15)  # percent; it starts at 80, with nothing plugged in
await phone.battery.plug("usb")  # or "ac"; charging=False: the battery takes nothing
await phone.battery.unplug()
```

The level stays until the next call. UPower acts on a low one as on a real
device: NixOS puts the guest to sleep at 2 percent, and a sleeping guest answers
no test. `services.upower.percentageAction` moves that point.
`checks.battery` proves all of this.

A phone's screen is also dense. `vivarium.display.ppi = 410` tells the guest how
large a 1080x2340 screen is, and a compositor may choose its scale by that. It
reads 70x140 mm, because Linux keeps whole centimetres. The pictures and the
coordinates stay the same.

`vivarium.display.gpu = true` lets the guest draw on the host's GPU, for WebGL
or an app that needs one. QEMU cannot read such a frame, so the guest takes the
pictures: `vivarium.display.capture` names a command in it that writes the
screen as PPM. `vm.screen` then works as before, once the compositor runs. A
build sandbox has no GPU, so run such a test by hand; `checks.gpu` is one. The
guest's drawing commands run in the host's QEMU and on its GPU, so do this only
with a guest you trust.

OCR misreads. Wait for lowercase words where you can: tesseract read
`VIVARIUM` in the console font as `UIUARIUM`. When a wait times out, the
error holds what OCR read and the path of a screenshot.

`vivarium.display.enable` gives a QEMU guest a `virtio-gpu` screen, an
absolute pointer (`virtio-tablet`) and a getty on tty1. Every method
of `vm.screen` goes through QEMU's monitor, so it works whatever the guest runs
(with `vivarium.display.capture`, the guest's command stands in for `screendump`):

| method | through |
| --- | --- |
| `screenshot`, and the OCR in `read`, `text`, `find`, `wait`, `click_text` | `screendump`, then nixos-test's tesseract and magick preprocessing |
| `send_key`, `send_chars` | the human monitor's `sendkey`, on q35's PS/2 keyboard |
| `move`, `click`, `press`, `release`, `drag`, `scroll` | `input-send-event`, to the tablet |
| every method of `vm.touch` | `input-send-event`, to `virtio-multitouch` |
| every method of `vm.mouse` | `input-send-event`, to `virtio-mouse` |
| every method of `vm.motion` | the agent, to a HID sensor that a service in the guest makes through `/dev/uhid` |

Three facts, the first two measured:

- q35 has a VMware mouse, and the guest's driver makes it QEMU's
  current absolute pointer. Every `abs` event then went to it, and the
  tablet saw none. The runner adds `vmport=off` when a guest has a
  display.
- OCR reads PPM, not PNG: nixos-test's `imagemagick_light` has no PNG
  codec. `screenshot` writes PNG.
- QEMU gives a button to the device whose driver started last. So the runner
  binds the tablet to the screen, and a guest with a touchscreen or a relative
  mouse has a virtio keyboard in place of q35's PS/2 keyboard and mouse.

`nix build --file . checks.screen checks.touch` proves each claim with a
negative control; CI runs both on the QEMU lane. Under UML and containers, `vivarium.display`
fails the evaluation, and a method fails naming the option.

## Declare what a guest needs from the host

Before any guest boots, the runner checks what each guest needs from
the host, templates included. A run that lacks something stops there,
and says so for each item: what is missing, why the guest needs it and
how to give it.

```console
[vivarium] this host cannot run the guests; nothing booted:
  kvm (/dev/kvm does not exist): QEMU and libkrun run the guest on KVM (guests: one)
    fix: load kvm_intel or kvm_amd on the host; in a Nix build, the daemon binds /dev/kvm into the sandbox of a derivation that asks for kvm
```

A host that has no KVM can still run the test on the `uml` backend, which needs none:
[Backends](../backends.md) compares them.

A QEMU or krun guest needs `/dev/kvm`, and a container guest needs what
`container.probe()` checks: user namespaces, subordinate ids, a cgroup.
A guest module declares more with `vivarium.needs`:

```nix
vivarium.needs.br-netfilter = {
  on = "kernel";   # the kernel the guest runs on: checked only for a container guest
  kind = "path";   # or "device": a node the runner can read and write
  path = "/proc/sys/net/bridge/bridge-nf-call-iptables";
  why = "kube-proxy's rules never see traffic between pods on one node";
  remedy = "load br_netfilter on the host (modprobe br_netfilter)";
};
```

`on = "host"` is checked for every guest. Check the function, not a
module name: a built-in module can have no `/sys/module` entry. A module
the kernel loads on use, such as a link type, needs no entry.
