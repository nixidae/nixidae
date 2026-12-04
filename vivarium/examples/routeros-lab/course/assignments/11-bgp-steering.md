# Assignment 11: steer the traffic

Read first: [BGP](../prereads/5-bgp.md), the parts about which route
wins and traffic engineering.

## Goal

The company's line to isp1 is big and cheap; the line to isp2 is small
and costs per gigabyte. The boss wants all traffic on isp1, both ways,
and isp2 only as a backup. That takes two different tools: one for the
traffic you send, and one for the traffic you get.

## Tasks

1. Outbound: make `edge` send all its internet traffic through isp1,
   for every prefix it learns from both. Set the local preference on
   the routes that come in from isp1. Check with a traceroute from
   `192.0.2.1`.
2. Inbound: look at `transit`, and find which provider it sends
   `192.0.2.0/24` traffic through. Make the internet like isp1 better:
   prepend your AS on what you send to isp2. Prepend 3 times. Check at
   `transit`.
3. Look at isp2. Which way does isp2 send traffic for `192.0.2.0/24`
   now? Run a traceroute from isp2's network `198.18.2.1` to
   `192.0.2.1`. Explain what you see, from the order in which a router
   picks a route.
4. Check that the backup still works: disable `edge`'s `isp1` port,
   check both directions, and enable it again.

## Hints

- Input filters: a chain on the connection's `input.filter=`. The
  action `set bgp-local-pref`. The default is 100.
- Output filters: `set bgp-path-prepend N` leaves your AS N times on
  the path in total.
- A change to a filter rule reaches the routes in some seconds, with no
  restart of the session.
- `/routing route print detail where dst-address=192.0.2.0/24` on
  `transit` and on isp2. Look for `as-path`, `local-pref` and which
  route is active.

## You are done when

- [ ] `edge`'s active routes to `198.51.100.0/24` and `203.0.113.0/24`
      go through isp1 (`100.65.1.1`).
- [ ] `transit`'s active route to `192.0.2.0/24` goes through isp1, with
      the AS path `64501,65010`.
- [ ] isp2 has your prefix with your AS three times on the path.
- [ ] With `edge`'s `isp1` port disabled, `edge` pings `198.51.100.1`
      from `192.0.2.1`, and `transit` reaches `192.0.2.1` through isp2.

## Questions

1. Why is outbound traffic easy to steer and inbound traffic hard?
2. Task 1: local preference stays inside your AS. Why would it make no
   sense to send it to a neighbour?
3. Task 3: isp2 still sends traffic for your prefix straight to you,
   over the small line. Why does your prepending not change isp2's
   mind? Who else on the internet would ignore it the same way?
4. Why do networks seldom prepend more than 3 times? What happens to a
   prepended route when the other link fails?
5. Another way to steer inbound traffic is to announce two `/25`
   halves to isp1 and only the `/24` to isp2. Why does that work? Why
   do many networks drop routes longer than `/24`?
