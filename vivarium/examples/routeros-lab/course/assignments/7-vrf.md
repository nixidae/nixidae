# Assignment 7: VRF

Read first: [Tunnels](../prereads/4-tunnels.md), the part about VRFs.

## Goal

The servers become a separate customer: their network must be apart
from the users' in routing, not only in the firewall. Move VLAN 20 on
`edge` into a VRF of its own, `servers`. Then let through exactly what
the company still needs, and nothing else:

- The servers keep their DHCP, their name service and their way to the
  internet.
- The `dev1`-`dev4` tunnel from assignment 6 keeps working.
- No other path joins users and servers.

This is the hardest assignment. Change one thing at a time, and test
after each change.

## Tasks

1. Before you start: list what works between users and servers now.
   Ping `dev3` and `dev4` from `dev1` and from `dev2`, test the tunnel,
   and fetch a page on `dev3`.
2. On `edge`, put `vlan20` into a new VRF named `servers`. Look at
   `edge`'s routing tables, then test everything in your list from task
   1 again. Write down what broke.
3. Look at your firewall rules and interface lists. What happened to
   the ones that named `vlan20`? Make them right again.
4. Give the servers their way to the internet back: a route in the
   `servers` table that leads into `main`. Fetch a page on `dev3`. It
   still fails. Follow the reply: where does NAT hand it, and what
   route does it look for there? Add what is missing.
5. Test again: can the users reach the servers now? Close what should
   not be open, in the firewall.
6. Get the tunnel working again. Its packets need a route both ways:
   find which way task 4 already gave them, and leak the smallest route
   that gives them the other. Let only the tunnel's packets through
   the firewall.

## Hints

- `/ip vrf`, `/routing table`, `/ip route print where routing-table=...`.
- A route into another VRF names it after `@` in the gateway:
  `gateway=192.0.2.1@main`, or `gateway=ether5@blue`.
- A route has `routing-table=`, which table it goes in.
- When a port joins a VRF, a firewall rule that names the port goes
  invalid. `print` marks it with an `I`, and RouterOS writes over its
  comment with what to use instead: the VRF's name. Fix the rule with
  `set`, by its number from `print`, and write its comment again. An
  interface list that holds the port needs the same change.
- `/ip firewall filter add ... place-before=` puts a rule where you
  want it. Give rules a `comment`: `[find comment="..."]` is the
  reliable way to pick one in a command.
- In a forward rule, match the servers by their addresses. A rule with
  `out-interface=servers` does not see packets that a leaked route
  sends into the VRF.
- Old flows keep their old path: after a change, clear
  `/ip firewall connection`, or wait.
- A route needs both ways (preread 2). A leak that works one way only
  makes a path that looks open and is not.
- A service on `edge` itself lives in one VRF. `/ip dns print` shows
  which one the name server serves. Test names with a cache flushed on
  both ends (`/ip dns cache flush`): an old answer from a cache hides a
  broken name server.

## You are done when

- [ ] `/ip vrf print` on `edge` shows `servers` with `vlan20`.
- [ ] `dev1` and `dev2` get no answer from `dev3` or `dev4`.
- [ ] `dev3` renews its DHCP lease and fetches a web page.
- [ ] With the DNS cache flushed on `dev3` and on `edge`, `dev3`
      resolves a name it never asked for before.
- [ ] The tunnel pings from assignment 6 work both ways again.
- [ ] `/ip firewall filter print` on `edge` shows no invalid rule.
- [ ] You still log in to `edge` with SSH and WinBox.

## Questions

1. After task 2, which routing table held `192.168.20.0/24`, and which
   held `192.168.10.0/24`? Why did that break the tunnel?
2. Task 4: describe the path of a web page from the internet to `dev3`,
   table by table. Why does the reply need a route in `main`?
3. The route from task 4 lets users' packets reach the servers again.
   Then why did their pings still fail, before you added firewall rules?
   Why is "it fails anyway" not good enough?
4. Which routes carry the tunnel's packets each way, in which table?
   Why is your leak the smallest one that works?
5. With a VRF and a firewall, what does each one protect against? Could
   you drop either one?
