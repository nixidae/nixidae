# Assignment 9: BGP, tell me your networks

Read first: [BGP](../prereads/5-bgp.md).

## Goal

Your company has grown. It now has its own addresses, `192.0.2.0/24`,
and its own AS number, 65010. It buys a second way to the internet from
a provider, isp1, over a new cable. The old line on `wan` stays as it
is, for the rest of the course.

isp1 sent you this:

> Welcome to isp1. Your link: `100.65.1.0/30`. We are `100.65.1.1`, you
> are `100.65.1.2`. Our AS is 64501. Set up eBGP to us from AS 65010 and
> announce `192.0.2.0/24`. We accept that prefix and nothing else. We
> send you every route we have, and a default route.

In this assignment you start a BGP session to isp1, announce your
network to the internet, and reach the internet from your own
addresses.

## Tasks

1. Give `edge`'s `isp1` port its address. Ping isp1.
2. Give the company's network a home on `edge`: a bridge with no ports,
   named `own`, with the address `192.0.2.1/24`. A bridge with no ports
   is always up, so the address and its route never go away. Routers
   use this trick for a "loopback" address.
3. Set up BGP on `edge`: an instance with your AS and `192.0.2.1` as
   router ID, and a connection to isp1. Announce nothing yet.
4. Find the session and read its state. Then read the routes isp1 gave
   you: how many, and through which ASes did each one come? Which of
   them does `edge` use? isp1 sends a default route: does `edge` use
   it, and why?
5. Announce `192.0.2.0/24` to isp1.
6. Log in to `transit`, "the internet", and look for your prefix. Read
   its AS path. Providers and the public run "looking glasses" for
   this: a router you can ask what it sees.
7. From `edge`, ping `198.51.100.1` from your own address `192.0.2.1`.
   Then ping it from `edge` with no source address. Explain the
   difference.
8. From `dev1`, ping `203.0.113.1`. It fails. Find out where the answer
   goes. Fix it on `edge` with source NAT, so that the users go out to
   isp1 from an address in `192.0.2.0/24`.
9. Try to announce `10.0.0.0/8` as well. Find out what isp1 does with
   it. Then take it away again.

## Hints

- `/routing bgp instance`, `/routing bgp connection`. `local.role=ebgp`.
- `/routing bgp session print` lists the sessions that run. A session
  that is not there is not up. `/log print where topics~"bgp"` says
  why.
- What `edge` announces comes from an address list:
  `/ip firewall address-list`, and the connection's `output.network=`.
  BGP announces a prefix from the list only when the router has a
  route to that exact prefix.
- `/routing bgp advertisements print` shows what goes out to each
  neighbour.
- `/routing route print where bgp`. `print detail` shows the AS path
  and the communities. On a provider, a route with the flag `F` came
  in and was filtered out.
- `/ping 198.51.100.1 src-address=192.0.2.1`,
  `/tool traceroute 198.51.100.1 src-address=192.0.2.1`.
- The firewall from assignment 5 is still on `edge`. BGP is TCP port
  179. Find out who opens the session.
- `/ip firewall nat`, `action=src-nat`, `to-addresses=`. The NAT rule
  is in and the ping still fails? It is the trap from assignment 3: look
  at `/ip firewall connection print` on `edge`. A traceroute is a new
  flow, so it gets through.

## You are done when

- [ ] `edge`'s session to isp1 is established.
- [ ] `transit` has a route to `192.0.2.0/24` with the AS path
      `64501,65010`.
- [ ] From `edge`, `/ping 198.51.100.1 src-address=192.0.2.1` gets
      answers.
- [ ] From `dev1`, `/ping 203.0.113.1` gets answers.
- [ ] isp1 has no route to `10.0.0.0/8` from you, and `edge` announces
      only `192.0.2.0/24`.
- [ ] `dev1` still downloads a web page from the internet, through
      `wan`.

## Questions

1. Task 4: what is the difference between the routes isp1 sent and the
   routes `edge` uses? Which route wins for `198.51.100.1`, and which
   for `1.1.1.1`? Why?
2. Task 6: read the AS path at `transit`. What does each number mean,
   and in which order? Why does `transit` not need to know the address
   of your link to isp1?
3. Task 7: why does a ping from `edge` with no source address fail, or
   go another way?
4. Task 8: why did `dev1`'s ping fail before the NAT? Why is NAT to
   `192.0.2.0/24` the fix here, and what would a company with many
   addresses do instead?
5. Task 9: what stopped `10.0.0.0/8`? What would happen on the internet
   if isp1 did not filter? Who else should filter it?
6. The firewall: who opened the BGP session? What would break if the
   other side had to open it?
7. Task 8: which packets does your NAT rule change? Does it change
   packets that `edge` itself sends to isp1? What would that do to the
   BGP session?
