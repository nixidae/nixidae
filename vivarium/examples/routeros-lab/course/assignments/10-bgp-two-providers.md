# Assignment 10: two providers

Read first: [BGP](../prereads/5-bgp.md), the parts about who pays whom
and route leaks.

## Goal

One provider is one way to fail. The company buys a second line, from
isp2, and wants the internet to reach `192.0.2.0/24` through either
provider, whichever works. This is **multihoming**.

isp2 sent you this:

> Your link: `100.65.2.0/30`. We are `100.65.2.1`, you are `100.65.2.2`.
> Our AS is 64502. Announce your prefix to us over eBGP. We send you
> every route we have, and a default route.

isp2 is not as careful as isp1. Its letter does not say what it
accepts from you.

## Tasks

1. Give `edge`'s `isp2` port its address, and start a BGP session to
   isp2 the same way as to isp1. Announce `192.0.2.0/24` to isp2 too.
   Make the source NAT from assignment 9 cover isp2 as well.
2. Look at `transit`. How many routes does it have to `192.0.2.0/24`
   now, and which one does it use?
3. Look at isp2: its routes to `198.51.100.0/24` and to `198.18.1.0/24`.
   Which neighbour does isp2 send that traffic to? Run a traceroute
   from isp2 to `198.51.100.1`. Look at what `edge` sends to isp2.
   You have leaked a route. Find out why.
4. Fix the leak on `edge`: each provider gets `192.0.2.0/24` and
   nothing else. Write the filter so that it stays right when you add
   a third provider.
5. Take isp1 away: disable `edge`'s `isp1` port. Measure how long
   `transit` takes to move its route to isp2. Check that `edge` still
   reaches `198.51.100.1` from `192.0.2.1`. Then enable the port again.
6. A worse failure: the cable to isp1 stays up, but isp1 stops
   answering. Make it happen with a firewall rule on `edge` that drops
   all that comes from `100.65.1.1`. Measure again, and read the log.
   Then remove the rule.

## Hints

- `/routing bgp advertisements print`: what `edge` sends, to whom.
- `/routing filter rule`, with `chain=` and `rule=`. A rule is a small
  program: `if (dst in 10.0.0.0/8) { reject }`. `dst ==` matches one
  prefix exactly, `dst in` the prefix and all inside it. Rules run in
  order: end the chain with a rule that decides for every route. Then
  the connection's `output.filter-chain=`.
- RouterOS sends every BGP route it uses to every eBGP neighbour, unless
  an output filter stops it.
- `/tool traceroute` on a provider: `src-address=` one of its own
  networks.
- The providers' sessions use a hold time of 9 seconds:
  `/routing bgp session print` shows `hold-time`.
- `/log print where topics~"bgp"`.
- The session to isp1 does not come back after task 5? Look at
  `/ip firewall connection print where dst-port=179`, and at the source
  address of `edge`'s own BGP connection. Your NAT rule may change more
  than the users' packets.

## You are done when

- [ ] `edge`'s sessions to isp1 and isp2 are both established.
- [ ] `transit` has two routes to `192.0.2.0/24`: one through isp1, one
      through isp2.
- [ ] isp2 uses no route through you: its routes to `198.51.100.0/24`
      and `198.18.1.0/24` go to `transit` or to isp1.
- [ ] `edge` announces `192.0.2.0/24`, and nothing else, to each
      provider.
- [ ] With `edge`'s `isp1` port disabled, `edge` still pings
      `198.51.100.1` from `192.0.2.1`, `dev1` pings `203.0.113.1`, and
      `transit` reaches `192.0.2.1` through isp2.

## Questions

1. Task 2: both routes at `transit` have the same AS path length. How
   did `transit` pick one?
2. Task 3: draw the path of a packet from isp2's network to
   `198.51.100.1` during the leak. Whose link carries it, and who pays
   for that link? Why did isp2 like the leaked route better than its
   own route from `transit`?
3. Task 3: name a real route leak and what it broke. Search for "BGP
   route leak" and a year.
4. Task 4: why does a filter of the form "only my own prefixes, then
   reject" stay right, where "reject what I got from isp1" does not?
5. Task 5: `edge` withdrew its route at once, but `transit` took
   seconds. Why? What decides the time?
6. Task 6: why is this failure slower to find than a cable that goes
   down? What do networks use to find it within a second?
