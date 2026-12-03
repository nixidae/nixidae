# Assignment 2: the switch

Read first: [Layer 2](../prereads/1-layer2.md).

## Goal

Make `switch` a switch: one layer 2 network that joins `edge` and the
four devices. Then give every device an address on that network, watch
the switch learn where each device is, and find the largest packet the
network carries.

## The plan

| Device | Interface | Address |
| --- | --- | --- |
| edge | `trunk` | `192.168.1.1/24` |
| dev1 | `lan` | `192.168.1.11/24` |
| dev2 | `lan` | `192.168.1.12/24` |
| dev3 | `lan` | `192.168.1.13/24` |
| dev4 | `lan` | `192.168.1.14/24` |

## Tasks

1. Before you change anything: give `dev1` and `dev4` their addresses
   from the plan, and ping `dev4` from `dev1`. Write down what happens,
   and why.
2. On `switch`, make a bridge, and make `trunk` and `port1` to `port4`
   its ports.
3. Give every device its address from the plan.
4. From `dev1`, ping every other address in the plan.
5. Look at the switch's MAC address table. Match each entry to a device
   by its MAC address.
6. Look at the ARP table on `dev1`.
7. From `dev1`, find the largest packet that reaches `dev4` in one
   piece: ping with "don't fragment" set and a growing size. Then send
   a bigger packet without "don't fragment".
8. Watch the frames: run the sniffer on `dev4`'s `lan` port while
   `dev1` pings `dev4`. Find the ARP request and the echo request.

## Hints

- `/interface bridge`, `/interface bridge port`, `/interface bridge host`.
- `/ip address add`, `/ip arp`.
- `/ping` takes `size=` and `do-not-fragment`.
- `/tool sniffer quick interface=lan`. The sniffer keeps running until
  you press Ctrl+C.

## You are done when

- [ ] `/interface bridge port print` on `switch` lists `trunk` and
      `port1` to `port4`.
- [ ] `dev1` gets answers from `192.168.1.1`, `.12`, `.13` and `.14`.
- [ ] `/interface bridge host print` on `switch` shows each device's MAC
      address on the port its cable is on: `dev1` on `port1`, and so on.
- [ ] `/ping 192.168.1.14 size=1500 do-not-fragment` from `dev1` gets
      answers, and `size=1501` with `do-not-fragment` does not.

## Questions

1. Task 1: why did the ping fail before the bridge existed? Which layer
   was missing?
2. A ping from `dev1` to `dev4` crosses `switch`. Does `switch` need an
   IP address for that? Why, or why not?
3. What does `dev1` send before the first echo request to a new
   neighbour, and why? Show it in your sniffer output.
4. What does `size=1501 do-not-fragment` print, and what is the MTU of
   `lan`? Why did the bigger packet without "don't fragment" get
   through?
5. Unplug a cable in your mind: `dev4` moves from `port4` to `port1`.
   What happens to the MAC address table, and how fast?
