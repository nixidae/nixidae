# Connect guests with networks

A guest has an uplink, `vec0`, to the host and the internet. Every other
network of a test is a segment: an Ethernet cable or switch between
guests.

## Put guests on a segment

`vivarium.lan` puts a guest on one segment, as `vec1`:

```nix
nodes.server.vivarium.lan = { network = "lan"; address = "192.168.1.1/24"; };
nodes.client.vivarium.lan = { network = "lan"; address = "192.168.1.2/24"; };
```

A guest joins as many segments as it has `vivarium.interfaces`. The
attribute name is the interface's name in the guest. `segment` names the
cable it is plugged into: every interface naming the same segment, in
any guest, is on one link.

```nix
nodes.leaf1.vivarium.interfaces = {
  uplink.segment = "leaf1-spine1";                 # IPv6 link-local only
  servers = { segment = "rack1"; addresses = [ "10.1.0.1/24" "fd01::1/64" ]; };
};
nodes.spine1.vivarium.interfaces = {
  leaf1.segment = "leaf1-spine1";                  # the other end of uplink
};
```

So a router's configuration says `uplink` and means that link, on every
backend. The runner gives NIC n of guest i the MAC `52:54:00:12:n:i`, and
the guest finds the interface to name by that address. `vivarium.lan` is
shorthand for `interfaces.vec1`.

Where to say what:

- in a guest, `/etc/hosts` has every peer address as `<host>.<segment>`,
  and the `vec1` address as the bare hostname;
- in a phase, `vm.interface("leaf1")` is the guest's interface on that
  segment: its `name`, `addresses` and `mac`;
- the run prints each guest's interfaces once, at boot.

The default route of the uplink has metric 2048, in IPv4 and IPv6. So a default route on
a segment wins when its metric is lower, and the guest then reaches the outside through
that segment.

Two guests on a segment get the two ends of one socketpair, and the host
stays out of the data path. Three or more get a hub in the runner.

A segment's own settings are on the test, not on a guest:

```nix
segments.wan = { mtu = 1500; hub = true; capture = true; };
```

- `mtu` is the MTU of every interface on the segment. A segment with no
  `mtu` gives each interface its guest's `vivarium.mtu`. A segment that
  a guest's uplink joins takes no `mtu`.
- `hub` passes the frames of a two-member segment through the runner, as
  three members always do. The runner then sees every frame, at a cost
  per frame. `checks.iperf` on UML: at MTU 1500 a hub carries 3.6
  Gbit/s against 7.0 direct; at 65000, about 25 either way.
- `capture` writes every frame on the segment to `<out>/pcap/<name>.pcap`
  from boot, and makes the segment a hub. The file has no size limit:
  `checks.iperf` at MTU 65000 with a capture wrote 17 GB in 10 s, at 14
  Gbit/s.
- A name in `segments` that no interface joins is an evaluation error.
- `vivarium reload` refuses a changed `segments`: a segment is wired when
  the guests boot.

`nix build --file . checks.segment-mtu` checks the MTU and the hub;
`checks.segment-cut` checks a cut, a restore and a capture.

`nix build --file . checks.segments` checks segments across backends.
`examples/frr-clos` builds a CLOS fabric of FRR switches on this: BGP
unnumbered, EVPN L2 and symmetric L3 (`nix build --file . checks.frr-clos`).

Guests run a 65000-byte MTU by default (`vivarium.mtu`), because the frame
size decides what a segment carries: about ten frames wait on a socket
before the sender blocks (`net.unix.max_dgram_qlen`, which a Nix sandbox
cannot raise). [What a segment carries](../backends.md#what-a-segment-carries)
has measurements.

## Reach a guest from the host

A guest's uplink is `10.0.2.15/24`, with its relay as the router on
`10.0.2.2` and answering DNS on `10.0.2.3`. Every such guest gets the same
address: each has a relay of its own, and two guests that must reach each
other do it on a segment. In a run with a router guest, each guest has an
address of its own on the uplink, and the guests reach each other there.

`vivarium.uplink.proxy = "vsock"` is the uplink of a NixOS guest on every
backend (nixidae/nixidae#1404, nixidae/nixidae#1522). The relay runs in
the guest, in a network namespace behind `vec0`, and carries each flow
over vsock to an egress on the host. A container has no vsock device: its
relay and the egress share two unix sockets instead. The runner binds
each inbound port and hands it to the egress, which takes new ones while
it runs (`vivarium switch`).

A cloud image, an appliance or a network system cannot run the relay, so it
sits behind the run's router. A run that sets `router.enable = false` and holds such a
guest with an uplink fails to evaluate.

So `vivarium.inbound` lists the guest ports, one entry each. Nothing else
reaches the guest from the host, ssh included: the default is empty. While the
run goes, `vivarium switch` takes a changed list, and a phase adds a port with
`Machine.open_inbound` and removes it with `close_inbound`.

```nix
vivarium.inbound = [
  { guest = config.vivarium.sshPort; }                  # ssh, for ssh_config
  { guest = 6443; }                                     # any free host port
  { host = 8080; guest = 80; }                          # host port 8080
  { guest = 53; protocols = [ "tcp" "udp" ]; }          # one host port for both
  { address = "0.0.0.0"; host = 9090; guest = 9090; }   # off the machine too
];
```

An entry with no `host` takes any free host port when the guest boots.
`<out>/access.json`, `ssh_config` and `Machine.reachable(port, protocol)`
name it. A test asks `reachable`; it never writes a host port.

`address = null`, the default, means 127.0.0.1. Every guest of every
run shares it, so a bind is the claim: two runs that ask for one fixed
port meet there, and the second fails by name.

Four things to know:

- **A fixed port that is taken fails the boot by name.** First come, first
  served: the run that binds it first keeps it.
- **A fixed privileged port fails too.** Nothing here may bind below
  `net.ipv4.ip_unprivileged_port_start` (1024 on most hosts). Leave `host`
  unset, or ask for a port at or above it.
- **In a Nix build every port is random.** `--random-ports` does the same
  by hand, and the MCP `start` passes it.
- **Two guests of one run cannot share a fixed host port.** Evaluation
  fails and names both.

## Reach the host from a guest

A guest with an uplink reaches the host's own loopback services at
`10.0.2.2`: a server on the host's `127.0.0.1:5432` answers the guest at
`10.0.2.2:5432`. This is on purpose, and there is no switch for it. A test
or a lab can use a server on the host with no setup.

**So software in a guest reaches every service that listens on the host's
loopback, also one that asks for no password.** Do not run software you do
not trust in a guest with an uplink on a host with such services. With
`--offline`, and in a sandboxed check, the run has a loopback of its own,
and the guest does not reach the host's.

## Cut a link or capture its frames

Do it on the host, not in the guest: it then works the same on a guest
with no `nft` or `tcpdump`. The segment must be a hub
(`segments.core.hub = true`, or three members or more).

A phase cuts or captures a hub segment through `vms.segment(name)`, on
every backend:

```python
core = vms.segment("core")
await core.cut("leaf1")  # every interface of leaf1 on core; "leaf1/eth1" is one
await core.restore("leaf1")  # no argument: every member
path = await core.capture()  # <out>/pcap/core.pcap, from now on
await core.end_capture()
```

- A cut drops every frame to and from the member. The interface keeps
  its carrier, so a routing protocol finds the failure from its hold
  timer.
- A capture holds every frame a member sends, a cut member's too. The
  run's events hold each cut and restore, with the phase that made it.
- A two-member segment without `hub` refuses both: the runner does not
  see its frames.
- `vivarium ctl --out O segment core cut leaf1` and the MCP tool
  `segment` do the same, paused or running. `segment core` shows it.

## Make a link slow or long

A guest's `link` is its cable: a delay, jitter, loss and a rate, in each
direction. netem applies them. The values are `tc-netem(8)`'s own spelling.
`send` and `receive` set one direction, as the guest sees it, in place of
the value for both.

```nix
nodes.a.vivarium.uplink.link.delay = "20ms";   # the router shapes its port to a
nodes.c.vivarium.uplink.link = {               # a home line: fast down, slow up
  rate = "50mbit";
  send.rate = "10mbit";
};
nodes.c.vivarium.lan.link = { delay = "30ms"; loss = "1%"; };   # c shapes its own vec1
```

- The delay is in each direction. A round trip between two guests adds
  twice each guest's delay. Above, `a` to a plain guest takes 40 ms.
  Each direction may have its own: `send.delay = "10ms"` with
  `receive.delay = "30ms"` gives the same 40 ms round trip.
- The router shapes a guest's uplink, so the uplink of a guest of any
  kind can take a link. The guest shapes a `vec1` or any other
  `interfaces.<name>` itself.
- The delayed frames are in memory: the router's for an uplink, the
  guest's own for an interface. Measured on krun: 85 MB of frames at
  50 ms and 6 Gbit/s, and 100-130 MiB more router memory. The router
  has 512M on krun and 256M on UML. Raise its `vivarium.memory` for a
  long, fast link.
- TCP over a long link is as fast as the guests' socket buffers allow,
  not the link. At 50 ms with the defaults: 582 Mbit/s. With
  `net.ipv4.tcp_rmem` and `tcp_wmem` at 512 MiB: 6.2 Gbit/s.
- `rate` counts whole frames, and `vivarium.mtu` is large: a
  65000-byte frame takes 0.52 s at 1mbit. Give a slow link an MTU of
  1500.
- A link with a `rate` holds frames for its `buffer`, 100 ms by default,
  then drops them, as a real link does. Measured at 20 Mbit/s under
  load, with 40 ms of delay: a ping waited at most 166-222 ms on the four
  backends, against 1.2 s with no bound. `buffer = "2s"` tests
  bufferbloat. While frames wait out a delay, netem holds up to `limit`,
  100000: its own default, 1000, drops at a long delay, and the drops
  look like loss.
- On UML, the kernel has high-resolution timers for netem. Without
  them, each shaped direction waits for the next 10 ms tick.
- A template's instances share one port on the router, so a template
  takes no uplink link. A guest that is not NixOS takes only an uplink
  link, behind the router. Both fail at evaluation.

`checks.link` proves both paths and both directions. `checks.link-refusals`
proves what evaluation refuses.

### Change a link while the run goes

A phase changes a cable with `vms.link(guest, device)`, or
`Machine.link(device)`. The device is `vec0` when you leave it out.

```python
from vivarium_runner import Direction, Link

await vms.link("b").set(Link(delay="200ms", loss="2%"))      # a bad day
await vms.link("c").set(Link(send=Direction(rate="1mbit")))  # c's uplink gets slow
await vms.link("c", "vec1").set(Link())                      # no link at all
await vms.link("b").reset()                                  # what Nix declares
```

- `set` makes the `Link` the whole cable. Values it leaves out are not
  kept from before. `Link` has the fields of `vivarium.uplink.link`, and
  refuses a value tc cannot read, as evaluation does.
- `reset` puts back the link that Nix declares for the device.
- The phase does not need the router. Behind the router, `vms.link("b")`
  shapes the router's port to `b`, from its other end.
- `set` drops the frames that the old link holds. Measured: of 100 pings
  10 ms apart across one `set`, none were lost on QEMU, krun and the
  container, and none or one on UML.
- A change lasts until the next `set` or `reset`. A device that goes
  away and comes back gets the link that Nix declares.
- Every NixOS guest can take a link, also one that declares none. A
  template's instance cannot take an uplink link, and a guest that is not
  NixOS cannot take a link on its own devices. `MachineError` names why.

The guest program `vivarium-link` applies a link, at boot and here. In a
guest, `vivarium-link apply vec1 --link '{"delay": "5ms"}'` does the same
by hand.

## Give a lab its own way out

The router guest is the management switch: every guest's `vec0` is on its
uplink. A lab's data plane is a segment of its own. Give the segment a
`router`, and the router joins it as a gateway to the outside
(nixidae/nixidae#1523):

```nix
segments.lab.router = { address = "10.9.0.1/24"; address6 = "fd00:9::1/64"; };
nodes.d.vivarium.interfaces.lab.segment = "lab";
```

- The router serves DHCP there, with itself as the gateway and no DNS
  server. A NixOS guest's interface on the segment with no `addresses`
  leases, and its default route goes through the lab, ahead of the
  uplink's. A guest of another kind configures the interface itself.
- Each router network is a VRF on the router, with a relay of its own to
  the host's egress, on a vsock port of its own. The router forwards
  nothing, and a relay listens in its own VRF only. `checks.router-network`
  shows that no TCP, UDP or other IP datagram crosses the router between
  two networks or the uplink, and that a network reaches no other
  network's relay.
- The router names its interface after the segment, and its VRF
  `vrf-<segment>`: a segment name is at most 11 characters.
- The networks' subnets stay apart, and apart from the uplink's
  `10.0.2.0/24` and `fd00:10:0:2::/64`: the run refuses an overlap when it
  evaluates. No forward reaches a router network's guest.
- A lab guest reaches the host's loopback through the gateway `10.0.2.2`,
  as an uplink guest does. The egress knows each flow's network by its
  vsock port, and refuses a lab's flow to a host port that a forward of
  this run binds (`checks.router-network`). The egress knows only its own
  run's forwards: a lab still reaches another run's forwards on
  `127.0.0.1`.
