# Preread 1: layer 2, Ethernet

Read this before assignments 1 and 2.

Layer 2 moves a frame from one network card to another on the same
network segment. It knows nothing about IP addresses or routes. Its
addresses are MAC addresses, and its devices are switches.

## The Ethernet frame

Every frame on the wire has this shape. The numbers are bytes.

```text
+-------------+-------------+-----------+--------------------+-----+
| destination |   source    | EtherType |      payload       | FCS |
|     MAC     |     MAC     |           |                    |     |
|      6      |      6      |     2     |    46 to 1500      |  4  |
+-------------+-------------+-----------+--------------------+-----+
 <----------- header: 14 bytes -------->                     trailer
```

- **Destination MAC**: the card that must take the frame.
- **Source MAC**: the card that sent it. A switch learns from this field.
- **EtherType**: what the payload is. `0x0800` is IPv4, `0x0806` is ARP,
  `0x86DD` is IPv6, `0x8100` is a VLAN tag (below).
- **Payload**: the packet of the layer above, at most 1500 bytes. A
  shorter payload is padded to 46 bytes.
- **FCS**: a checksum. A card drops a frame whose checksum is wrong.

## MAC addresses

A MAC address is 6 bytes, written in hexadecimal: `52:54:00:12:01:00`.

- On a real card, the first 3 bytes name the maker (the OUI), and the
  maker gives the rest. Look up an OUI to learn who made a device.
- In the first byte, bit 0 set means a group (multicast) address, and
  bit 1 set means a locally administered address: software chose it,
  not a maker. The lab's `52:54:00:...` addresses have bit 1 set
  (`0x52` is `01010010`): vivarium, the software that starts the lab's
  virtual machines, makes them up.
- `ff:ff:ff:ff:ff:ff` is broadcast: every card on the segment takes it.

Every card has its own address. Look at them with
`/interface ethernet print`.

## How a switch forwards

A switch (in RouterOS: a **bridge** with ports) keeps a table of MAC
addresses and the port it saw each one on.

1. A frame arrives. The switch writes "this source MAC is on this port"
   into its table.
2. It looks up the destination MAC.
   - Known: it sends the frame out of that one port.
   - Unknown, or broadcast: it sends the frame out of every other port.
     This is **flooding**.

The set of ports a broadcast reaches is a **broadcast domain**. Every
device in it is on one layer 2 network. RouterOS shows the table with
`/interface bridge host print`.

## ARP: from an IP address to a MAC address

A device that sends an IP packet to a neighbour must know the
neighbour's MAC address. ARP finds it:

1. "Who has 192.168.1.14? Tell 192.168.1.11." This goes out as a
   broadcast.
2. The owner answers to the asker alone: "192.168.1.14 is at
   52:54:00:12:01:03".
3. The asker keeps the answer in its ARP table (`/ip arp print`).

ARP works only inside one broadcast domain. To reach another network, a
device sends the frame to a router's MAC address. That is preread 2.

## VLANs: several networks on one switch

A VLAN (IEEE 802.1Q) divides one switch into several broadcast domains.
Each VLAN has a number, the VLAN ID, from 1 to 4094. A frame in a VLAN
never reaches a port of another VLAN.

On a link that carries several VLANs, each frame has a 4-byte **tag**
after the source MAC:

```text
+-------------+-------------+--------+-----+-----+---------+-----------+---------+-----+
| destination |   source    |  TPID  | PCP | DEI | VLAN ID | EtherType | payload | FCS |
|     MAC     |     MAC     | 0x8100 |     |     |         |           |         |     |
|      6      |      6      |   2    | 3 b | 1 b |  12 b   |     2     | to 1500 |  4  |
+-------------+-------------+--------+-----+-----+---------+-----------+---------+-----+
                            <-------- the tag: 4 bytes -------->
```

- **TPID** `0x8100` stands where the EtherType was: "a tag follows".
- **PCP**: 3 bits of priority. **DEI**: 1 bit, "drop me first".
- **VLAN ID**: 12 bits, so 4096 values. 0 and 4095 are reserved.

Two kinds of switch port:

| Port | Frames on the wire | Typical use |
| --- | --- | --- |
| **access** (untagged) | no tag; the switch adds the port's VLAN (its **PVID**) when a frame comes in, and removes it when one goes out | a PC, a printer, one device |
| **trunk** (tagged) | each frame carries its tag | switch to switch, switch to router |

The device on an access port does not know that a VLAN exists. A
router on a trunk has one VLAN interface for each VLAN.

## MTU: how big a packet may be

The **MTU** (maximum transmission unit) is the largest packet an
interface sends in one piece. For Ethernet it is 1500 bytes: the
payload, not the 14 header bytes or the 4 FCS bytes.

- A full untagged frame is 1518 bytes (14 + 1500 + 4). With a VLAN tag
  it is 1522: the tag does not reduce the MTU. A switch must accept
  the 4 extra bytes.
- "Jumbo frames" (an MTU of 9000, for example) are faster in a data
  centre, but every device on the path must agree. The cables in this
  lab carry 1500 bytes, and no port takes more.
- Many links carry less than 1500: PPPoE (1492), a provider's tunnel,
  a VPN. You cannot always assume 1500 on the path, and you meet this
  in practice sooner or later.
- A tunnel puts its own headers in front of the packet, so the packet
  inside must be smaller. That is preread 4.

When a packet is bigger than the MTU of the next link, there are two
choices:

- **Fragment** it: cut it into pieces that the receiver puts together.
  This costs time, and a lost piece loses the whole packet.
- **Drop** it, when the sender set the "don't fragment" (DF) bit. The
  router then sends back an ICMP message: "fragmentation needed, the MTU
  is N". The sender makes its packets smaller. This is **path MTU
  discovery**. A firewall that drops those ICMP messages breaks it:
  small packets work and big ones hang.

In RouterOS, `/ping` takes `size=` (the whole IP packet, in bytes) and
`do-not-fragment`. You use both in assignment 2.

## Look at it yourself

| Command | Shows |
| --- | --- |
| `/interface print` | interfaces, their MTU, and whether each is up |
| `/interface ethernet print` | each card's MAC address |
| `/ip neighbor print` | the devices on the other end of each port |
| `/interface bridge host print` | a bridge's MAC address table |
| `/ip arp print` | the ARP table |
| `/tool sniffer quick interface=lan` | the frames on a port, live (Ctrl+C stops) |
