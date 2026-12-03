# Assignment 8: MTU

Read first: [Layer 2](../prereads/1-layer2.md), the part about MTU, and
[Tunnels](../prereads/4-tunnels.md), the part about overhead.

## Goal

"Small packets work, big ones hang" is one of the most common faults in
real networks, and one of the hardest to find: ping works, a web page
starts to load, and an upload or a VPN freezes. The cause is almost
always the MTU: a link on the path that carries smaller packets than
the sender thinks, and an ICMP message that never comes back.

In this assignment you measure the MTU of the lab's links and of the
tunnel, make a link with a smaller MTU, break path MTU discovery on
purpose, and fix it in two ways.

Every dataplane cable in this lab is 1500 bytes, as real Ethernet is.
No port takes a bigger MTU.

## Tasks

1. On `dev1`, try to set the MTU of `lan` to 9000. Read the error. Then
   find the largest packet that crosses from `dev1` to `edge` with
   "don't fragment" set.
2. Through the tunnel from assignment 6: find the largest packet that
   goes from `10.255.0.1` to `10.255.0.4` with "don't fragment" set.
   Write down how many bytes the tunnel costs, and where they go.
3. Set the MTU of `wg0` to 1500 on both ends, and repeat task 2 with
   1500 bytes. It works. Find out how: watch `vlan10` on `edge` with
   the sniffer while `dev1` pings. Then set `wg0` back to what it was.
4. Your provider moves you to a new line. It carries a tunnel of its
   own, so it takes packets of at most 1400 bytes. Set the MTU of `wan`
   on `edge` to 1400.
5. From `dev1`, ping `1.1.1.1` with 1500 bytes and "don't fragment" set.
   Read the status column: who answers, and what does it say? Ping
   again: what changed, and why?
6. A security guide says: "drop all ICMP on every device". On `dev2`,
   add an `input` rule that drops all ICMP. Then make `dev2` forget
   what it learned (see the hints). From `dev2`, fetch a web page
   (small), then upload 4000 bytes (see the hints). The page works and
   the upload hangs. Find out why, with the sniffer on `edge` and the
   counters on `dev2`.
7. Fix `dev2` with the smallest change to its firewall that lets path
   MTU discovery work again. Keep the rule that drops the rest of ICMP.
8. Now say you cannot change the devices: give `dev3` the same "drop
   all ICMP" rule, make it forget, and see its upload hang too. Fix it
   on `edge` alone, for every device at once, with a rule that changes
   the TCP MSS.

## Hints

- `/interface ethernet set`, `/interface wireguard set`, `/ping` with
  `size=` and `do-not-fragment`.
- The sniffer: `/tool sniffer set filter-interface=vlan10`, then
  `/tool sniffer start`, ping, `/tool sniffer stop`, and
  `/tool sniffer packet print`. `print detail` shows each packet's
  `fragment-offset`: a piece of a fragmented packet has one above 0.
  Look at the ports the sniffer shows for that piece, and explain them.
- The ping's status column is narrow. Make the terminal wider, or add
  `count=1` and read the line.
- An upload of 4000 bytes, in one line (a public test server echoes
  it back; `http://postman-echo.com/post` works as well):

  ```
  :local d ""; :for i from=1 to=400 do={:set d ($d."0123456789")}; /tool fetch url=http://httpbin.org/post http-method=post http-data=$d output=user
  ```

- A device remembers the path MTU it learned for each destination, and
  then it never sends too big again: no black hole to see. To make it
  forget, disable `lan` and enable it again
  (`/interface ethernet disable lan`, then `enable`). Do it after you
  add the drop rule: an upload in the same second as the `add` can
  slip past the new rule.
- ICMP "fragmentation needed" is type 3, code 4. `icmp-options=` takes
  `type:code`.
- `/ip firewall mangle`, the action `change-mss`. Read what
  `clamp-to-pmtu` does. MSS is in preread 3.
- `/ip firewall filter print stats` shows what each rule caught.

## You are done when

- [ ] Setting the MTU of `lan` on `dev1` above 1500 fails.
- [ ] Through the tunnel, `size=1420 do-not-fragment` gets answers and
      `size=1421 do-not-fragment` does not.
- [ ] `edge`'s `wan` has MTU 1400, and from `dev1`, `/ping 1.1.1.1
      size=1500 do-not-fragment` says the packet does not fit.
- [ ] `dev2` drops ICMP in `input`, and still uploads 4000 bytes.
- [ ] `dev3` drops all ICMP in `input`, with no ICMP rule above it, and
      still uploads 4000 bytes: `edge` clamps the MSS.
- [ ] `dev1` still downloads a web page.

## Questions

1. Task 1: why does a port refuse an MTU, when RouterOS can do jumbo
   frames? What must hold for jumbo frames to work on a network?
2. Task 2: account for every byte between the tunnel's MTU and the
   link's. Why does WireGuard pick 1420 and not the exact number for
   IPv4?
3. Task 3: what did the sniffer show? Why is a tunnel with too big an
   MTU slow, even when it works?
4. Task 5: draw the path of the 1500-byte packet and of the answer.
   Which device made the answer, and from which address? What did
   `dev1` learn, and where does it keep it?
5. Task 6: why did the small page work and the big upload hang? Why did
   the TCP handshake work? Which packets did `dev2`'s rule drop, and
   who sent them?
6. Task 7: your rule lets in one kind of ICMP. Name two other ICMP
   messages a network needs, and what breaks without them. Would a
   rule that accepts `established,related` have fixed it too? Why?
7. Task 8: how does a router change what size of packets two other
   machines send each other? Why does it only work for TCP? What
   still breaks for UDP, for example a VPN?
8. In this lab only your end of `wan` is 1400; the provider's end stays
   at 1500. What does that mean for packets the provider sends you?
   What would you ask the provider for?
