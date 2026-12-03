# Assignment 4: VLANs

Read first: [Layer 2](../prereads/1-layer2.md), the part about VLANs, and
[Layer 3](../prereads/2-layer3.md).

## Goal

The company grows, and splits its network in two: `users` and
`servers`. Each gets a VLAN and an IP network of its own, on the same
switch and the same cables. `edge` routes between them, and gives every
device its address by DHCP, so no one types addresses by hand any more.

## The plan

| VLAN | Name | Network | edge | DHCP pool | Devices | Switch ports |
| --- | --- | --- | --- | --- | --- | --- |
| 10 | users | `192.168.10.0/24` | `192.168.10.1` | `.100` to `.199` | dev1, dev2 | port1, port2 |
| 20 | servers | `192.168.20.0/24` | `192.168.20.1` | `.100` to `.199` | dev3, dev4 | port3, port4 |

`trunk`, between `edge` and `switch`, carries both VLANs, tagged. The
device ports are access ports: the devices send and receive untagged
frames and know nothing of VLANs.

The `192.168.1.0/24` network of assignment 2 goes away.

## Tasks

1. On `switch`: give each device port its VLAN, and tell the bridge
   which VLANs go where (tagged on `trunk`, untagged on the device
   ports). Turn VLAN filtering on last, when the rest is in place.
2. On `edge`: make a VLAN interface for each VLAN on `trunk`, and move
   `edge`'s inside address from `trunk` to the VLAN interfaces, as the
   plan says.
3. On `edge`: run a DHCP server on each VLAN interface. It hands out an
   address from the pool, `edge` as the router, and `edge` as the name
   server.
4. On every device: remove the static address, the static route and the
   static name server from assignments 2 and 3, and get all three by
   DHCP instead.
5. Check that the NAT rule from assignment 3 still matches. Why does it?
6. From `dev1`, ping `dev2` and `dev3`, and run a traceroute to each.
7. On `switch`, sniff `trunk` while `dev1` pings `dev3`. Find the
   VLAN tags.

## Hints

- `/interface bridge port` has `pvid` and `frame-types`.
- `/interface bridge vlan` lists, for each VLAN, the tagged and the
  untagged ports.
- `/interface bridge set ... vlan-filtering=yes`. Without it the bridge
  ignores everything you set up in `/interface bridge vlan`.
- `/interface vlan`, `/ip pool`, `/ip dhcp-server`,
  `/ip dhcp-server network`, `/ip dhcp-client`.
- RouterOS has a setup wizard, `/ip dhcp-server setup`. Do it by hand
  first, so you know what each part does.
- Lost a device? Its management port still works. Fix it from there.

## You are done when

- [ ] `/ip dhcp-client print` on every device shows `bound`, with an
      address from its VLAN's pool.
- [ ] `/ip dhcp-server lease print` on `edge` shows four leases.
- [ ] `dev1` gets answers from `dev2` and from `dev3`.
- [ ] A traceroute from `dev1` to `dev2` has one hop (`dev2` itself), and
      to `dev3` two: `192.168.10.1`, then `dev3`.
- [ ] Every device still gets answers from `1.1.1.1` and resolves
      names.

## Questions

1. Draw one frame from `dev1` to `dev3` at each place it is: on
   `port1`, on `trunk` (both ways), on `port3`. Where does it have a
   tag, and which VLAN ID?
2. `dev1` reaches `dev2` without `edge`, but `dev3` only through `edge`.
   Why? Show the ARP table on `dev1` as proof.
3. Why turn VLAN filtering on last? What can go wrong in the other
   order?
4. What are the four DHCP messages between a device and `edge`? Which of
   them are broadcasts, and why?
5. A colleague plugs a new PC into `port3`. Which network is it on? Who
   decided that: the PC, the switch, or `edge`?
