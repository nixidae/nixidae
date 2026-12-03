# Preread 2: layer 3, IP and routing

Read this before assignment 3.

Layer 2 reaches the devices on one network. Layer 3, IP, joins networks
together: a **router** takes a packet from one network and sends it into
another.

## An IPv4 address is 32 bits

An address is 4 bytes. We write each byte in decimal, with dots between
them:

```text
192      .168      .10       .37
11000000  10101000  00001010  00100101
```

Each byte holds 0 to 255. The bits have these values, left to right:

```text
128  64  32  16   8   4   2   1
  0   0   1   0   0   1   0   1   =  32 + 4 + 1  =  37
```

## The network part and the host part

The first bits of an address name the **network**, and the rest name
the **host** (one device) on it. The **prefix length** says how many
bits are the network: `192.168.10.37/24` means "the first 24 bits".

The **netmask** says the same as 32 bits: a 1 for every network bit.

```text
/24    11111111.11111111.11111111.00000000   255.255.255.0
/26    11111111.11111111.11111111.11000000   255.255.255.192
/30    11111111.11111111.11111111.11111100   255.255.255.252
/16    11111111.11111111.00000000.00000000   255.255.0.0
```

To find the network of an address, do a bitwise AND of the address and
the mask: where the mask has a 0, the result has a 0.

```text
address   192.168.10.37    11000000.10101000.00001010.00100101
mask /26  255.255.255.192  11111111.11111111.11111111.11000000
          --------------------------------------------------- AND
network   192.168.10.0     11000000.10101000.00001010.00000000
```

In every network:

- The **network address** has all host bits 0: `192.168.10.0` above.
- The **broadcast address** has all host bits 1: `192.168.10.63` for
  this /26 (the last 6 bits are `111111` = 63).
- The hosts are the addresses between: `.1` to `.62`.
- So a network with `h` host bits holds `2^h - 2` hosts.

| Prefix | Mask | Addresses | Hosts | Example in this lab |
| --- | --- | --- | --- | --- |
| /24 | 255.255.255.0 | 256 | 254 | each VLAN, `192.168.10.0/24` |
| /26 | 255.255.255.192 | 64 | 62 | |
| /29 | 255.255.255.248 | 8 | 6 | |
| /30 | 255.255.255.252 | 4 | 2 | `wan`, `100.64.0.0/30`: the gateway and edge |
| /32 | 255.255.255.255 | 1 | 1 (one device) | a loopback address, assignment 6 |

**Subnetting** is cutting one network into smaller ones by moving the
line to the right. `192.168.10.0/24` holds four /26 networks:
`.0/26`, `.64/26`, `.128/26` and `.192/26`.

## Addresses you meet

| Range | What it is |
| --- | --- |
| `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` | private (RFC 1918): for inside a site, never routed on the internet |
| `100.64.0.0/10` | shared address space (RFC 6598): an internet provider's own network, as on `wan` here |
| `127.0.0.0/8` | the device itself |
| `169.254.0.0/16` | link-local: what a device takes when DHCP gives it nothing |

Private addresses explain why a home router needs NAT: preread 3.

## On the same network, or through a router?

A device that sends a packet compares the destination with its own
network:

- **Same network** (same result after the AND): it finds the
  destination's MAC with ARP and sends the frame straight there.
- **Another network**: it sends the frame to a router's MAC address.
  The IP destination stays the same; only the layer 2 destination
  changes.

## The routing table

Every device with IP has a **routing table**: a list of prefixes, each
with where to send packets for it. RouterOS shows it with
`/ip route print`.

| Kind | Where it comes from | Example |
| --- | --- | --- |
| connected | an address on an interface | `192.168.1.0/24` on `lan` |
| static | you add it | `10.255.0.4/32` through `10.99.0.2` |
| default | a static route for everything else | `0.0.0.0/0` through `192.168.1.1` |
| dynamic | DHCP, or a routing protocol such as OSPF or BGP | |

For each packet the router takes the **longest prefix that matches**.
For `192.168.10.37`, a route for `192.168.10.0/24` wins over
`0.0.0.0/0`, because 24 bits is more specific than 0.

A route needs a way back. A reply from the far end must find a route
to the sender, on every router on the path. When a ping goes out and no
answer comes back, look at the return path first.

## TTL

Each IP packet has a TTL (time to live). Every router lowers it by 1,
and drops the packet at 0. So a routing loop does not live for ever.
`traceroute` uses this: it sends packets with TTL 1, 2, 3, … and
each router that drops one says who it is.

## ICMP

ICMP carries IP's own messages: echo request and reply (ping),
"destination unreachable", "time exceeded" (traceroute),
"fragmentation needed" (preread 1).

## Look at it yourself

| Command | Shows |
| --- | --- |
| `/ip address print` | addresses, and the network each one is on |
| `/ip route print` | the routing table |
| `/ip route print where 192.168.10.37 in dst-address` | the routes that match one address |
| `/ping 192.168.10.1` | whether an address answers |
| `/tool traceroute 1.1.1.1` | each router on the path |
