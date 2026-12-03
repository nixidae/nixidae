# Preread 3: layer 4, firewalls and NAT

Read this before assignments 3 and 5.

IP brings a packet to a device. Layer 4 brings it to one **program** on
that device, by a **port** number from 0 to 65535. A web server listens
on TCP port 443, SSH on 22, DNS on UDP 53, WinBox on TCP 8291.

## UDP

UDP sends single messages (datagrams). It adds 8 bytes: source port,
destination port, length, checksum.

- No connection, no order, no resend. A lost datagram is lost.
- Fast and simple. DNS, DHCP, voice, video and WireGuard use it.
- When the program needs order or resends, it does them itself.

## TCP

TCP gives a program a reliable stream of bytes. It adds at least 20
bytes: ports, a sequence number, an acknowledgement number, flags and
a window.

A connection starts with a **three-way handshake**:

```text
client                          server
  |  SYN       seq=x              |
  | ----------------------------> |
  |  SYN+ACK   seq=y, ack=x+1     |
  | <---------------------------- |
  |  ACK       ack=y+1            |
  | ----------------------------> |
  |       data in both ways       |
  |  FIN ... FIN ... ACK          |   the close
```

- Every byte has a sequence number. The receiver acknowledges what it
  got, and the sender sends again what was not acknowledged.
- The **window** says how much the receiver can take now: flow control.
- The SYN and the SYN+ACK each carry the **MSS** (maximum segment
  size): the most data the sender of that SYN wants in one segment. On
  Ethernet it is 1460: the MTU, 1500, minus 20 bytes of IP and 20 of
  TCP. Each side sends segments no bigger than the MSS the other side
  asked for. A router on the path may lower the MSS in a SYN it
  forwards (assignment 8).
- `RST` ends a connection at once: "no program listens on that port".

## A connection is five values

Source address, source port, destination address, destination port,
protocol: the **5-tuple**. It names one flow. A reply has the same five
values, with source and destination swapped.

## Connection tracking

A router with a firewall keeps a table of the flows that pass through
it: **connection tracking** (RouterOS: `/ip firewall connection print`).
Each packet gets a state:

| State | Meaning |
| --- | --- |
| `new` | the first packet of a flow: a TCP SYN, the first UDP datagram |
| `established` | a packet of a flow that already saw packets both ways |
| `related` | a new flow that belongs to a known one, such as an ICMP error about it |
| `invalid` | fits no flow: a stray TCP ACK, a broken packet |

UDP and ICMP have no handshake, so the router makes a flow from the
first packet and forgets it when nothing passes for some seconds.

## A stateful firewall

A firewall is an ordered list of rules. The first rule that matches a
packet decides what happens to it. A stateful firewall uses the states
above, and so it needs few rules:

1. Accept `established` and `related`: the replies to what you allowed.
2. Drop `invalid`.
3. Accept the `new` flows you want, by interface, address, port.
4. Drop the rest.

Rule 1 is the point. You decide who may **start** a connection. The
answers come back by themselves, and nobody can send a reply to a
question that was never asked.

RouterOS has three chains in `/ip firewall filter`:

| Chain | Packets |
| --- | --- |
| `input` | to the router itself: DNS to it, ping to it, WinBox to it |
| `forward` | through the router, from one network to another |
| `output` | from the router itself |

An empty chain accepts everything. A rule list that ends in "drop"
blocks what no rule above allowed, so order matters: a rule under the
final drop never runs.

## NAT

**NAT** (network address translation) rewrites addresses in a packet as
it passes. Connection tracking remembers each rewrite and undoes it on
the reply.

**Source NAT** (`srcnat`) rewrites the source. **Masquerade** is source
NAT to the address of the interface the packet leaves by:

```text
dev1 192.168.10.100  ->  edge  ->  the internet
  src 192.168.10.100:40000            src 100.64.0.2:40000
  dst 1.1.1.1:53                      dst 1.1.1.1:53

reply  dst 100.64.0.2:40000  ->  edge looks it up  ->  dst 192.168.10.100:40000
```

Without it, a reply to `192.168.10.100` finds no way back: private
addresses are not routed outside (preread 2). So one public address
serves a whole site.

**Destination NAT** (`dstnat`) rewrites the destination: a "port forward"
sends what comes to the router's port 8080 to an inside server's port 80.

NAT works on flows. It decides when a flow starts, and every later
packet of that flow gets the same treatment. A flow that started before
you added a NAT rule keeps going **without** NAT until it ends. When a
change "does not work", look in `/ip firewall connection print`; you
can remove an old flow there.

## Look at it yourself

| Command | Shows |
| --- | --- |
| `/ip firewall filter print stats` | the rules and how many packets each one matched |
| `/ip firewall nat print stats` | the NAT rules |
| `/ip firewall connection print` | the tracked flows, with addresses before and after NAT |
| `/tool torch interface=wan` | the flows on an interface now |
| `/tool sniffer quick interface=wan ip-protocol=tcp` | the packets themselves |
