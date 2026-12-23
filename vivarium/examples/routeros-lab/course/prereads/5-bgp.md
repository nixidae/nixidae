# Preread 5: BGP

Read this before assignments 9 to 13.

## The internet is a network of networks

The internet has no centre. It is some 75 000 networks, each run by one
organisation: a provider, a university, a company, a cloud. Each of them
is an **autonomous system** (AS), with a number of its own (an ASN).
An AS decides alone how it routes inside itself. Between them, all of
them speak one protocol: **BGP**, the Border Gateway Protocol.

BGP tells each AS which addresses every other AS has, and through which
neighbours it reaches them. It is not about the fastest path. It is
about **policy**: who pays whom, and who may send traffic through whom.

| Numbers | What they are |
| --- | --- |
| 1 - 64495 | public ASNs (also 131072 and up, 4 bytes) |
| 64496 - 64511 | for documentation: the providers in this lab |
| 64512 - 65534 | private, like `192.168.0.0/16` for addresses: your company here |

The addresses in this lab are reserved too, and never routed on the real
internet: `192.0.2.0/24`, `198.51.100.0/24` and `203.0.113.0/24` are for
documentation, and `198.18.0.0/15` is for benchmark tests of routers.

## Sessions

Two BGP routers are **neighbours** (or peers) when an operator on each
side has configured the other. BGP does not find neighbours by itself.
The two talk over TCP port 179, so a firewall can stop a session.

- **eBGP**: between two ASes, usually over a direct cable.
- **iBGP**: between routers of one AS. Not in this lab.

A session goes through states. `Idle`, `Connect` and `Active` mean "not
up": the TCP connection does not come up, or the other side refuses.
`Established` means up. Then each side sends the routes it is willing
to give, and after that only changes. A **keepalive** every few seconds
says "still here". When none comes for the **hold time**, the router
drops the session and every route it learned from it.

## A route and its attributes

A BGP route is a prefix with attributes:

- **AS path**: the ASes the route passed, newest first. `64501 64500`
  means: "I got it from 64501, which got it from 64500, which has the
  addresses". The last AS is the **origin**. A router drops a route that
  holds its own AS: that is how BGP stops loops.
- **Next hop**: where to send the packets. In eBGP, the neighbour's own
  address.
- **Local preference**: a number that one AS sets on routes as they
  come in, and never sends to another AS. Higher wins.
- **MED**: a hint from the neighbour about which of its links you should
  use. Weak; many ignore it.
- **Communities**: tags. See below.

## Which route wins

A router often has more than one route to a prefix: one from each
neighbour. It picks one, the **best path**, puts it in its routing
table, and gives only that one to its neighbours. In short, the order
is:

1. Highest local preference.
2. Shortest AS path.
3. Lowest origin type, then lowest MED.
4. eBGP over iBGP.
5. Tie breakers: the oldest route, the lowest router ID.

The longest match still comes first in the routing table: a `/25`
wins over a `/24` whatever BGP says about the `/24`. BGP picks among
routes to the same prefix.

## Who pays whom

Two ASes have one of two relationships:

- **Customer and provider**: the customer pays. The provider carries
  the customer's traffic everywhere, and tells everyone about the
  customer's prefixes.
- **Peers**: two networks of about one size that swap traffic for free,
  but only between their own customers. A peer never carries traffic
  for the other to a third party.

A **transit** provider is the top of the chain: it reaches every
network. From that follows what every AS gives to whom:

| Learned from | Sent to customers | Sent to peers | Sent to providers |
| --- | --- | --- | --- |
| a customer | yes | yes | yes |
| a peer | yes | no | no |
| a provider | yes | no | no |

And which route it likes best, by local preference: a customer's route
first (that one pays), a peer's route next (free), a provider's route
last (costs money). The providers in this lab use 200, 150 and 100.

## Route leaks

A company with two providers gets routes from both. If it sends the
routes from one provider to the other, it **leaks** them. The second
provider sees a customer route (local preference 200) to half the
internet, and sends its traffic there: through the company's small
link. Real leaks have taken large parts of the internet down for hours.

A company announces its own prefixes, and nothing else. Two filters
make sure, and every network needs both:

- The customer filters what it **sends**: only its own prefixes.
- The provider filters what it **takes**: only the prefixes the
  customer has registered. Often also a **maximum prefix** count: the
  session goes down when the customer sends too many.

## Communities

A **community** is a tag on a route: two numbers, `AS:value`. A route
may carry many. The AS in the tag says whose meaning it is:
`64501:80` means whatever AS 64501 says it means.

Providers publish lists of communities that their customers may set, to
ask the provider to do something with a route. Common ones:

- set the local preference in the provider's network: "only use this
  link as a backup";
- prepend the AS path toward some or all of the provider's neighbours;
- do not send the route to some neighbours;
- **blackhole**: drop all traffic to this address.

Providers also tag what they send: "learned from a customer", "from a
peer", "from transit", often with the city or the country. A customer
can then filter on the tags.

Some communities are **well known**, the same in every AS:

| Community | Meaning |
| --- | --- |
| `no-export` (65535:65281) | do not send it out of the AS that got it |
| `no-advertise` (65535:65282) | do not send it to any neighbour at all |
| `blackhole` (65535:666) | drop the traffic (RFC 7999) |

## Traffic engineering

A company with two links wants to decide which link its traffic uses.
It controls one direction much better than the other.

- **Outbound**, the traffic it sends: its own routers choose.
  Set a higher local preference on the routes from the link to use.
- **Inbound**, the traffic it gets: other networks choose. It can only
  ask:
  - **AS path prepending**: put its own AS on the path more than once on
    one link. The path looks longer, and many networks then pick the
    other link. Many, not all: local preference comes first.
  - **More specific prefixes**: the longest match wins everywhere. Most
    networks drop routes longer than `/24`, so this works only with
    address space to spare.
  - **Communities**: ask the provider to do it, inside its network
    where the decision is made.

## Blackholing (RTBH)

A denial of service attack sends more traffic to one address than the
link takes. Nothing the company does at its own end helps: the link is
full before the traffic reaches it. So it asks its provider to drop
the traffic for that one address, in the provider's network: it
announces the address as a `/32` with the provider's blackhole
community. The attack stops at the provider. So does every other
packet to that address: the attack wins for that address, and the rest
of the network lives.

## BGP in RouterOS 7

| Menu | What it holds |
| --- | --- |
| `/routing bgp instance` | your AS number and router ID |
| `/routing bgp connection` | one per neighbour: its address, its AS, your filters |
| `/routing bgp session` | the sessions that run. A session that is down is not in the list: `/log print where topics~"bgp"` shows the states and why |
| `/routing filter rule` | routing filters: rules in chains, like the firewall |
| `/routing route` | every route, BGP routes with their attributes |

- What a connection announces: `output.network=` names an address list
  (`/ip firewall address-list`). Each prefix in the list goes out when
  the router has a route to exactly that prefix.
- A routing filter rule is a small program in `rule=`:
  `if (dst in 192.0.2.0/24) { set bgp-local-pref 150; accept }`.
  `input.filter=` on a connection runs a chain on what comes in,
  `output.filter-chain=` on what goes out.
- `/routing route print detail where dst-address=198.51.100.0/24` shows
  every route to the prefix, the attributes, and which one won.
