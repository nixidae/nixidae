# Preread 4: tunnels, overlays and VRFs

Read this before assignments 6 and 7.

## A tunnel is a packet inside a packet

A tunnel takes a whole packet and puts it, as payload, into a new
packet with new headers. The new packet crosses the network like any
other. At the far end the tunnel takes the inner packet out and sends
it on.

```text
inner packet:            [ IP 10.255.0.1 -> 10.255.0.4 | ICMP echo ]
in the tunnel:  [ IP 192.168.10.100 -> 192.168.20.101 | UDP 13231 | WireGuard | inner packet ]
```

Two words for the two layers:

- The **underlay** is the network the tunnel packets cross: here the
  VLANs and edge. It sees only the outer headers.
- The **overlay** is the network the tunnel makes: here `10.255.0.0`
  addresses that edge never routes. It sees only the inner packet.

An overlay joins networks that the underlay keeps apart, or that do
not know about each other. It needs only one thing from the underlay:
that the two tunnel ends reach each other.

## Tunnel types

| Tunnel | Outer header | Carries | Encrypts | Typical use |
| --- | --- | --- | --- | --- |
| GRE | IP, protocol 47 | IP | no | simple router to router links |
| IPIP | IP, protocol 4 | IPv4 | no | the simplest one |
| VXLAN | UDP 4789 | Ethernet frames (layer 2) | no | data centre overlays |
| IPsec | ESP, protocol 50 | IP | yes | site to site VPN |
| **WireGuard** | UDP | IP | yes | VPN, site to site, road warrior |

## WireGuard

WireGuard is a small, modern encrypted tunnel. Each end has:

- a **key pair**. The private key never leaves the device; the peer
  gets the public key.
- a **listen port**, a UDP port.
- one **peer** entry for each far end, with:
  - the peer's **public key**;
  - its **endpoint**: the underlay address and port where it listens.
    One end can leave this empty and learn it from the first packet it
    gets;
  - its **allowed addresses**: the inner addresses that may come from
    this peer, and that go to it. This is WireGuard's routing table:
    "cryptokey routing". A packet from a peer with a source outside its
    allowed addresses is dropped;
  - a **keepalive**: a small packet every N seconds, which keeps the
    flow open in a stateful firewall or NAT on the path.

WireGuard says nothing when it is set up wrong: it sends no error. Look
at a peer's "last handshake" and its byte counters.

## Overhead and MTU

Each layer of headers costs bytes of the MTU (preread 1). WireGuard over
IPv4 adds 60 bytes: 20 IP + 8 UDP + 32 WireGuard. Over IPv6, 80. So a
WireGuard interface has an MTU of 1420, not 1500: the inner packet must
leave room for the outer headers.

A tunnel with too big an MTU fails in one of two ways. If the outer
packet may be fragmented, each big inner packet leaves as two
fragments: it works, but slower, and a lost fragment loses both. If it
may not, big packets are dropped: ping works and big transfers hang.
Assignment 8 shows the first in the lab.

## VRF: several routing tables in one router

A **VRF** (virtual routing and forwarding) is a routing table of its
own, with its own interfaces. A router with two VRFs acts like two
routers: a packet that comes in on an interface of VRF A is routed in
table A, and never reaches an interface of VRF B unless you allow it.

You already use one. In this lab each device's `ether1` is in a VRF
named `mgmt`, apart from the `main` table of the dataplane. That is why
you can always log in, whatever you do to the dataplane routes. Look
at `/ip vrf print` and `/ip route print where routing-table=mgmt`.

Common uses:

- **Management** apart from the traffic, as here.
- **Customers** apart from each other on one provider router, with
  addresses that may overlap.
- **Guests** apart from staff.

**Route leaking** lets chosen routes cross from one VRF to another: a
route in table A whose gateway is in table B. In RouterOS a gateway
names its VRF after `@`: `gateway=192.0.2.1@main`. Leak only what
you mean to. A leaked default route lets a VRF reach the internet; a
leaked /32 lets one address through and nothing else.

## Look at it yourself

| Command | Shows |
| --- | --- |
| `/interface wireguard print` | each WireGuard interface, its port and public key |
| `/interface wireguard peers print detail` | each peer, its last handshake and byte counters |
| `/ip vrf print` | the VRFs and their interfaces |
| `/ip route print where routing-table=mgmt` | one VRF's routes |
| `/ping 10.0.2.2 vrf=mgmt` | a ping routed in one VRF |
