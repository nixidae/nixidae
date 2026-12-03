# Assignment 1: get in

Read first: [Layer 2](../prereads/1-layer2.md), and the lab's
[README](../../README.md) up to "The network".

## Goal

Find your way into every device, three ways, and draw the network from
what the devices tell you. A network engineer who arrives at a new site
does this first: before you change a network, you find out what it is.

## Tasks

1. Start the lab.
2. Log in to `edge` with SSH, and to `switch` with WinBox.
3. On `edge`, find the management port, its address and the VRF it is
   in. Find out what `ether1`'s address came from.
4. On every device, list its interfaces and their MAC addresses.
5. On every device, list the neighbours it sees, and on which port.
   From that alone, draw the network on paper: every device, every
   port name, every cable. Then compare your drawing with the lab's.
6. Connect WinBox to `edge`, and from there reach `dev4` over RoMON.
7. On `dev1`, ping the gateway's management address `10.0.2.2`. Then
   ping it again, routed in the `mgmt` VRF.

## Hints

- `/system identity`, `/interface`, `/ip address`, `/ip vrf`,
  `/ip dhcp-client`, `/ip neighbor`.
- `/ping` takes a `vrf=` argument.
- In WinBox, "Neighbors" and "Connect To RoMON" are on the login screen
  and in the Tools menu.

## You are done when

- [ ] Every device's prompt shows its own name, such as `[admin@edge] >`.
- [ ] `/ip address print` on each device shows one address, on `ether1`,
      in VRF `mgmt`, from `10.0.2.0/24`.
- [ ] `/ip neighbor print` on `switch` shows `edge` on `trunk` and each
      `devN` on `portN`.
- [ ] Your drawing matches the lab's drawing, port names included.
- [ ] You have a WinBox session on `dev4` through RoMON.
- [ ] On `dev1`, `/ping 10.0.2.2` fails and `/ping 10.0.2.2 vrf=mgmt`
      gets answers.

## Questions

1. Which protocol does `/ip neighbor` use to find neighbours? At which
   layer does it work? Could it find a neighbour behind a router?
2. Why does `/ping 10.0.2.2` fail on `dev1`, when `ether1` has an
   address on that very network?
3. RoMON reaches `dev4` although no dataplane port has an IP address.
   How? What does that tell you about the layer RoMON works at?
4. The SSH port on your computer leads to port 22 on `ether1`. Why does
   it make sense that SSH listens only in the `mgmt` VRF?
