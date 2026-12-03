# Assignment 5: the firewall

Read first: [Layer 4](../prereads/3-layer4.md).

## Goal

Until now, everything reaches everything: the internet may talk to
`edge`, and a server may start a connection to any user's PC. Write a
stateful firewall on `edge` for this policy:

- **users** (VLAN 10) may start connections to the servers and to the
  internet.
- **servers** (VLAN 20) may start connections to the internet, and to
  nothing inside. They still answer the users.
- `edge` itself answers ping from anywhere, DNS and DHCP from inside
  only, and SSH and WinBox from the management network. Nothing from
  `wan` may start a connection to `edge`.
- Everything else is dropped.

## Tasks

1. Before you write a rule: from `dev3`, ping `dev1`. It works. Write
   down why that is a problem for the company.
2. Make two interface lists on `edge`: `LAN`, with both VLAN
   interfaces, and `WAN`, with `wan`. Rules that name a list stay right
   when you add a VLAN.
3. Write the `input` chain: what may reach `edge` itself.
4. Write the `forward` chain: what may cross `edge`.
5. Test each line of the policy, both what it allows and what it
   drops. Read the packet counters of each rule while you test.

## Hints

- `/interface list`, `/interface list member`, `/ip firewall filter`.
- A rule matches on `chain`, `connection-state`, `in-interface`,
  `in-interface-list`, `out-interface-list`, `protocol` and more. Its
  `action` is `accept` or `drop`.
- The order of the rules is the order RouterOS tries them. `print`
  shows the numbers; `move` changes the order.
- Preread 3 lists the four rules every stateful firewall starts with.
- **Do not lock yourself out.** The management VRF keeps its own
  routes, but the firewall sees its traffic like any other: a final
  drop in `input` takes SSH and WinBox with it. A rule names a port in
  a VRF by the VRF's name, so the management port is `mgmt` in a rule,
  not `ether1`. Add the final drop rules last, and test SSH right
  after. Locked out anyway? The serial console still works: ask your
  teacher.
- A drop rule does not stop a ping that ran while you added it: that
  flow is already `established`. Stop the ping, wait ten seconds, and
  try again, or remove the flow in `/ip firewall connection`.
- `/ip firewall filter print stats`, and `reset-counters-all`.

## You are done when

- [ ] `dev1` gets answers from `dev3`.
- [ ] `dev3` gets no answer from `dev1`, and the counter of the rule
      that drops it goes up while it tries.
- [ ] `dev3` still gets answers from `1.1.1.1` and fetches a web page.
- [ ] `dev3` gets answers from `192.168.20.1`.
- [ ] You still log in to `edge` with SSH and WinBox.
- [ ] The devices still lease their addresses and resolve names: on
      `dev3`, `/ip dhcp-client renew` and then `:resolve example.com`.
- [ ] Your rule list is short enough to explain each line in one
      sentence.

## Questions

1. `dev1` pings `dev3`, and the reply comes back from the servers VLAN.
   Which rule lets the reply through? Why can `dev3` not start the
   same exchange?
2. What does the `invalid` state catch? Give an example.
3. What is the difference between the `input` and the `forward` chain?
   A ping from `dev3` to `192.168.20.1`, and a ping from `dev3` to
   `dev1`: which chain sees each?
4. What happens to a DHCP request from a new device, packet by packet,
   with your rules? Which rule accepts it?
5. Why does a firewall end with "drop everything", and not with
   "accept everything"? What is the cost of that choice?
