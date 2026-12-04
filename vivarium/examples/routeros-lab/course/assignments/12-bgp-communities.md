# Assignment 12: communities

Read first: [BGP](../prereads/5-bgp.md), the parts about communities
and blackholing.

## Goal

In assignment 11 you steered traffic with the tools every BGP router
has. They work only as far as your direct neighbours' choices allow.
isp1 offers more: its customers can tag their routes with communities,
and isp1 then acts on the tags inside its own network, where the
decisions are made. Most large providers publish such a list. This is
isp1's.

### isp1's communities (AS 64501)

What you may send us, on your own prefix:

| Community | What we do |
| --- | --- |
| `64501:80` | local preference 80 in our network: below our routes from transit. We use your route only when we have no other. |
| `64501:120` | local preference 120: above transit, below our peer. |
| `64501:1`, `64501:2`, `64501:3` | we prepend 64501 one, two or three more times toward our peer and transit. |
| `64501:666` | blackhole: we drop all traffic to this address. Only on a `/32` inside your prefix. We do not send it on. |

We honour `no-export`.

What we send you, on every route but the default route:

| Community | Where we learned the route |
| --- | --- |
| `64501:1000` | from one of our customers, or our own network |
| `64501:2000` | from our peer, isp2 |
| `64501:3000` | from our transit provider |

Customer routes get local preference 200 in our network, peer routes
150, transit routes 100.

## Tasks

1. Look at the routes `edge` gets from isp1, with their communities.
   For each prefix, say where isp1 learned it.
2. isp1 works on your link tonight. Before it starts, move the inbound
   traffic off isp1 without taking the session down. Try two ways, one
   at a time, and after each find out who still sends to you through
   isp1:
   - tag your prefix `64501:3` toward isp1;
   - tag your prefix `64501:80` toward isp1.

   Use traceroutes to `192.0.2.1`: from `transit` (from
   `198.51.100.1`), and from isp1's other customers (from
   `198.18.1.1`). The work is done: take the tags away again.
3. Traffic to isp2's own customers (`198.18.2.0/24`) should go straight
   to isp2: it then never crosses a third network. Use isp1's tags:
   on `edge`, give the routes that isp1 learned from its peer a lower
   preference than the same routes from isp2. All other traffic stays
   on isp1.
4. Someone attacks `192.0.2.66`. Give `edge` that address. Check that
   `transit` reaches it. Then have isp1 blackhole it, and check from
   `transit` again: `192.0.2.66` is gone, `192.0.2.1` still answers.

## Hints

- `/routing route print detail where bgp` shows `bgp.communities`.
- In a routing filter: `bgp-communities includes 65010:7` to match a
  tag, `append bgp-communities 65010:7` to add one. The rules of a chain
  run in order,
  so a rule above another one can change what the next one sees.
- `/routing filter rule add ... place-before=` puts a rule higher in a
  chain.
- `/ip address add address=192.0.2.66/32 interface=own`. The `/32`
  route is then there for BGP to announce. It must go to isp1 only.
- `/ping 192.0.2.66 src-address=198.51.100.1` on `transit`.
- On isp1, a blackholed route has the flag `B`.

## You are done when

- [ ] `edge`'s active route to `198.18.2.0/24` goes to isp2
      (`100.65.2.1`), and to `198.51.100.0/24` still to isp1.
- [ ] isp1 has `192.0.2.66/32` from you with `64501:666`, and isp2 has
      no route to `192.0.2.66/32`.
- [ ] `transit` cannot ping `192.0.2.66`, and can ping `192.0.2.1`.
- [ ] `transit`'s active route to `192.0.2.0/24` goes through isp1, with
      the AS path `64501,65010`.

## Questions

1. Task 2: which of the two tags moved `transit`, and which moved isp1's
   own customers? Explain each from the order in which a router picks a
   route. Which tag fits "isp1 works on the link", and why?
2. Task 2: what would `64501:80` do that prepending by hand at `edge`
   (assignment 11) could not?
3. Task 3: why is a route through isp1 to isp2's customers worse than
   the route straight to isp2, when the AS paths are `64501,64502` and
   `64502`? Why did you need a filter at all, after assignment 11?
4. Task 4: the attack still fills isp1's network up to the blackhole.
   Where would you like the traffic to stop instead? What does RFC 7999
   add for that?
5. Task 4: a customer could announce someone else's `/32` with
   `64501:666`. What stops that at isp1? What would happen without it?
6. Why does isp1 tag the routes it sends you? Name one more filter a
   customer could build on the tags.
