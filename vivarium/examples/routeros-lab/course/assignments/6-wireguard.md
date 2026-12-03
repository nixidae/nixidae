# Assignment 6: WireGuard

Read first: [Tunnels](../prereads/4-tunnels.md).

## Goal

`dev1` (a user) and `dev4` (a server) must talk privately: encrypted,
and on addresses of their own that no other device routes. Build a
WireGuard tunnel between them, over the network you built. The tunnel
is the overlay; the VLANs and `edge` are its underlay.

## The plan

| | dev1 | dev4 |
| --- | --- | --- |
| WireGuard interface | `wg0` | `wg0` |
| Listen port | UDP `13231` | UDP `13231` |
| Tunnel address | `10.99.0.1/30` | `10.99.0.2/30` |
| Loopback address | `10.255.0.1/32` | `10.255.0.4/32` |

A **loopback** address belongs to the device, not to a port. Here it
stands for a service that only the other end may reach. RouterOS has no
loopback interface: an empty bridge does the job.

Your firewall from assignment 5 stays as it is. The servers may not
start a connection to the users, so decide which end starts the tunnel.

## Tasks

1. From `dev1`, ping `10.255.0.4`. It fails: nothing routes that
   address yet.
2. On both devices: make the WireGuard interface, and write down its
   public key.
3. On both devices: give `wg0` its tunnel address, and make the
   loopback with its address.
4. On both devices: add the other end as a peer, with its public key and
   the addresses that may come through the tunnel from it. Give the end
   that starts the tunnel an endpoint and a keepalive.
5. On both devices: add a route to the other end's loopback through the
   tunnel.
6. From `dev1`, ping `10.255.0.4` from its own loopback address, and run
   a traceroute. Then the other way, from `dev4`.
7. On `edge`, watch the tunnel go by while `dev1` pings: what does
   `edge` see?

## Hints

- `/interface wireguard`, `/interface wireguard peers`.
- A peer's `allowed-address` takes a list: the tunnel address and the
  loopback.
- `/ping` takes `src-address=`; `/tool traceroute` too.
- `/interface wireguard peers print detail` shows each peer's last
  handshake and byte counters. No handshake: look at keys, endpoint,
  port and firewall, in that order.
- `/tool torch interface=vlan10` on `edge` shows flows with their ports.
- The endpoint is `dev4`'s address in VLAN 20. It came from DHCP: find
  it on `dev4`.

## You are done when

- [ ] `/ping 10.255.0.4 src-address=10.255.0.1` on `dev1` gets answers.
- [ ] `/ping 10.255.0.1 src-address=10.255.0.4` on `dev4` gets answers.
- [ ] A traceroute from `dev1` to `10.255.0.4` shows one hop.
- [ ] Both peers show a recent handshake.
- [ ] On `edge`, torch shows UDP port `13231` between the two devices'
      VLAN addresses, and no `10.255.0.0` address at all.

## Questions

1. A traceroute to `dev4`'s VLAN address shows two hops, and one to
   `10.255.0.4` shows one. Why? Where did `edge` go?
2. What would happen if `dev4` were the one with the endpoint and the
   keepalive? Try it, and explain it with your firewall rules.
3. What is the MTU of `wg0`? Why is it not 1500? Do a ping with
   `do-not-fragment` through the tunnel to find the largest packet.
4. `dev2` sends a packet with source `10.255.0.1` to `dev4`'s tunnel
   port. Does `dev4` take it? What stops it?
5. Your company has 50 sites, all to be joined like this. What would
   you change in the design?
