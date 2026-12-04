# Assignment 13: be the provider

Read first: [BGP](../prereads/5-bgp.md), the parts about who pays whom,
route leaks and communities.

## Goal

You change sides. isp2 hires you to make its network safe and useful
for its customers. Today isp2 takes whatever a customer sends, and it
offers its customers no communities. In assignment 11 that left you
with no way to keep isp2's traffic off the small line.

You work on isp2 as its engineer, and on `edge` as its customer. isp1's
router is a model of a careful provider: you may read its configuration
(`/routing filter rule print` on isp1, or `providers.nix`), as you would
read a colleague's router. Write isp2's in your own words.

## Tasks

1. As the customer, make a mistake on purpose: on `edge`, announce
   `10.0.0.0/8` to isp2 as well. Find out where `10.0.0.0/8` goes now:
   on isp2, on isp1, and on `transit`. Which networks now send traffic
   for `10.0.0.0/8` to your company?
2. As isp2: accept from the customer only the prefix it has registered,
   `192.0.2.0/24`, and only as a `/24`. Check that `10.0.0.0/8` is gone
   from isp2, isp1 and `transit`. Then take it away on `edge`.
3. As isp2: publish and build a "backup" community, `64502:80`, that
   sets the local preference of a customer's route to 80. Write it down
   as isp1 does: what the customer sends, and what isp2 does.
4. As the customer: tag your prefix `64502:80` toward isp2. Find out how
   isp2 now sends traffic for `192.0.2.0/24`, with a traceroute from
   `198.18.2.1`. Is the goal of assignment 11 met now?
5. As isp2: tag every route you send to the customer with where you
   learned it: `64502:1000` from a customer or your own network
   `198.18.2.0/24`, `64502:2000` from the peer, `64502:3000` from
   transit. Check the tags on `edge`.
6. Check that the backup still works: disable `edge`'s `isp1` port, and
   check that `transit` and isp2 reach `192.0.2.1`. Enable it again.

## Hints

- isp2's filter chains: `/routing bgp connection print` shows which
  chain each session uses. `/routing filter rule print` shows the
  rules.
- In a rule: `dst in 192.0.2.0/24 && dst-len == 24`, and `jump` to run
  another chain. A rule with no `accept` or `reject` goes on to the next
  rule.
- A customer's route that isp2 does not use as its best route is not
  sent on to `transit`: isp2's `upstream-out` chain sends only its
  customers' routes, by the tag `64502:1000`.
- A route that a provider filtered out shows with the flag `F`.

## You are done when

- [ ] isp2 filters a route from the customer outside `192.0.2.0/24`:
      when `edge` announces `10.0.0.0/8` to isp2, isp2 shows it with
      `F` and isp1 and `transit` do not have it. (Take it away again
      after the check.)
- [ ] isp2's active route to `192.0.2.0/24` goes through isp1
      (`100.65.3.1`), because of `64502:80`.
- [ ] From isp2, `edge` gets `198.18.2.0/24` tagged `64502:1000`,
      `198.18.1.0/24` tagged `64502:2000` and `198.51.100.0/24` tagged
      `64502:3000`.
- [ ] With `edge`'s `isp1` port disabled, isp2 and `transit` reach
      `192.0.2.1`.

## Questions

1. Task 1: isp1 filters its customers well. Why did `10.0.0.0/8` reach
   isp1 anyway? Whose filter should have stopped it, and whose filter
   could stop it as well?
2. Task 2: how does a real provider know which prefixes a customer may
   announce? Look up IRR (route objects) and RPKI (ROAs). What does
   each one prove, and what not?
3. Task 3: why 80 and not 50 or 99? Draw isp2's local preferences on
   one line: customer, backup customer, peer, transit.
4. Task 4: with `64502:80`, isp2 stops sending your prefix to
   `transit`. Why? Is that a problem for the backup?
5. A customer sends you the BLACKHOLE community on a `/32` of a prefix
   it does not own. What must your filter check before it blackholes?
6. What is a maximum prefix limit? What does it protect against that a
   prefix filter does not?
