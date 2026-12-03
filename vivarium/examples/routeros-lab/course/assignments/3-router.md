# Assignment 3: the router

Read first: [Layer 3](../prereads/2-layer3.md) and
[Layer 4](../prereads/3-layer4.md), the part about NAT.

## Goal

Make `edge` the company's router: its link to the internet provider,
the devices' way out, and their name server. On the way you see why a
network with private addresses needs NAT.

## The plan

Your internet provider (the `gateway`) gave you this:

| | |
| --- | --- |
| Your link | `wan`, on `edge` |
| Your address | `100.64.0.2/30` |
| The provider's router | `100.64.0.1` |
| Name servers | `1.1.1.1` and `8.8.8.8` |

Inside, the devices use `edge`, `192.168.1.1`, as their router and as
their name server.

## Tasks

1. On `edge`, give `wan` its address from the provider. Ping the
   provider's router.
2. On `edge`, add a default route through the provider's router.
   From `edge`, ping `1.1.1.1` and run a traceroute to it.
3. On every device, add a default route through `edge`.
4. From `dev1`, ping `1.1.1.1`. It does not work yet. Before you go on,
   find out why: follow the packet hop by hop, out and back. Use
   `/tool torch` or the sniffer on `edge`'s `wan` while `dev1` pings.
5. On `edge`, add the NAT rule that fixes it. From `dev1`, ping
   `1.1.1.1` again.
6. Make `edge` a name server for the devices: it asks the provider's
   servers, and answers the devices. Make every device use it.
7. From `dev1`, fetch a web page by name.

## Hints

- `/ip address`, `/ip route`, `/ip firewall nat`, `/ip dns`.
- A NAT rule for this has a chain, an action, and the interface the
  packets leave by.
- `/tool fetch url=http://example.com output=user` fetches a page and
  shows it.
- `/tool torch interface=wan` shows the flows on `wan` with their
  addresses.
- A traceroute shows one hop with no address: a router that does not
  send "time exceeded" (preread 2). Here that is the provider's router.
- Added the NAT rule and the ping still fails? Read the end of the NAT
  part of preread 3, then look at `/ip firewall connection print` on
  `edge`.

## You are done when

- [ ] `/ip route print` on `edge` shows a default route through
      `100.64.0.1`, and on each device one through `192.168.1.1`.
- [ ] `edge` gets answers from `1.1.1.1`.
- [ ] Every device gets answers from `1.1.1.1`.
- [ ] `:put [:resolve example.com]` on a device prints an address, and
      `/ip dns print` on the device shows `192.168.1.1` as its server.
- [ ] `/tool fetch url=http://example.com output=user` on `dev1` shows
      the page.

## Questions

1. Task 4: where did `dev1`'s ping get lost, out or back? Which device
   dropped it, and why? What did torch show as the source address on
   `wan`?
2. After the NAT rule: write the source and destination address of the
   echo request and of the echo reply, at `dev1`'s `lan` and at
   `edge`'s `wan`.
3. Why did `edge` itself reach the internet without NAT?
4. Show `edge`'s routing table. For `1.1.1.1` and for `192.168.1.13`,
   which route wins, and why?
5. Why is it better for the devices to ask `edge` for names than to ask
   `1.1.1.1` themselves?
