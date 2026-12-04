# A networking course on the RouterOS lab

You build the network of a small company, one step at a time. The lab
starts with every cable in place and nothing else: each device has its
management port and nothing on its dataplane. At the end, edge routes
two VLANs to the internet through a firewall, a WireGuard tunnel joins
two devices, and a VRF keeps the servers apart. Then the company gets
its own addresses and AS number, and speaks BGP to two providers that
come configured in the lab: `isp1`, `isp2`, and `transit`, the internet
behind them.

Each assignment starts where the one before it ended. Do them in order.

| | Read first | Assignment | You build |
| --- | --- | --- | --- |
| 1 | [Layer 2](prereads/1-layer2.md) | [Get in](assignments/1-get-in.md) | nothing: you find your way around |
| 2 | [Layer 2](prereads/1-layer2.md) | [The switch](assignments/2-switch.md) | one flat network on a bridge |
| 3 | [Layer 3](prereads/2-layer3.md), [Layer 4](prereads/3-layer4.md) | [The router](assignments/3-router.md) | routing, NAT and DNS to the internet |
| 4 | [Layer 2](prereads/1-layer2.md), [Layer 3](prereads/2-layer3.md) | [VLANs](assignments/4-vlans.md) | two VLANs, routing between them, DHCP |
| 5 | [Layer 4](prereads/3-layer4.md) | [The firewall](assignments/5-firewall.md) | a stateful firewall on edge |
| 6 | [Tunnels](prereads/4-tunnels.md) | [WireGuard](assignments/6-wireguard.md) | an encrypted overlay between dev1 and dev4 |
| 7 | [Tunnels](prereads/4-tunnels.md) | [VRF](assignments/7-vrf.md) | the servers in a routing table of their own |
| 8 | [Layer 2](prereads/1-layer2.md), [Tunnels](prereads/4-tunnels.md) | [MTU](assignments/8-mtu.md) | a smaller link, a broken and a mended path MTU discovery |
| 9 | [BGP](prereads/5-bgp.md) | [Tell me your networks](assignments/9-bgp-tell-me.md) | your own AS and prefix, announced to isp1 |
| 10 | [BGP](prereads/5-bgp.md) | [Two providers](assignments/10-bgp-two-providers.md) | a second provider, a route leak and its fix, failover |
| 11 | [BGP](prereads/5-bgp.md) | [Steer the traffic](assignments/11-bgp-steering.md) | local preference out, AS path prepending in |
| 12 | [BGP](prereads/5-bgp.md) | [Communities](assignments/12-bgp-communities.md) | a provider's communities: backup, prepending, blackholing, tags |
| 13 | [BGP](prereads/5-bgp.md) | [Be the provider](assignments/13-bgp-be-the-isp.md) | a provider's customer filter, a community and tags of your own |

## How to work

- Start the lab as the [lab's README](../README.md) says, and keep it up
  while you work: `up --daemonize` keeps it running after you close the
  terminal.
- **The lab forgets everything at `down`.** Keep a log: write every
  command you type into your report, in order, under the assignment it
  belongs to. To come back after a `down`, start the lab and paste your
  log into each device again. A command log is also how real network
  engineers plan and review a change.
- A pasted log is not the same lab twice. WireGuard makes new keys on a
  fresh device, and DHCP may hand out other addresses. After a paste,
  check the keys and the addresses your commands name, and fix them.
  Best: finish assignments 6 and 7 in one sitting.
- Management keeps you in: SSH, WinBox and RoMON stay up whatever you
  do to the dataplane's addresses and routes. A firewall is the
  exception: it filters management too (assignment 5 says how to keep
  it open). Do not change `ether1`, the `mgmt` VRF or `/ip service`.
- RouterOS helps you type: press Tab to complete a command or a value,
  and type `?` to list what may come next. `/` alone goes back to the
  top. Every menu has `print`, `add`, `set`, `remove` and `export`.
- To pick items in a command, use `[find ...]` and put the value in
  quotes: `remove [find comment="test"]`. An unquoted value can match
  nothing, and then `set` and `remove` change nothing and say nothing.
  The same holds for `print where ...`: an empty list may only mean
  a missing quote.
- The [RouterOS manual](https://help.mikrotik.com/docs/spaces/ROS/overview)
  has a page for each menu you use.

## Each assignment

- **Goal**: what you build, and why a real network has it.
- **Tasks**: what to do, in order. They say *what*, not the commands.
- **Hints**: the menus and words to look up.
- **You are done when**: checks you run yourself. Each one has an
  answer you can see. Do not go on until all of them hold.
- **Questions**: answer them in your report, in your own words.

## Your report

For each assignment, hand in:

1. Your command log, device by device.
2. The output of each "You are done when" check.
3. Your answers to the questions.
4. What went wrong, and how you found out why. This is the most
   important part.
