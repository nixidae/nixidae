# A RouterOS lab for learning networks

Six MikroTik RouterOS devices (CHR, the virtual machine edition) behind
a NixOS gateway, each on your own computer:

- `edge`, a router: the lab's way out to the internet, with NAT, and
  the gateway between two VLANs.
- `switch`, a bridge with VLAN filtering: one tagged trunk to `edge`,
  one untagged port for each device.
- `dev1` to `dev4`, the devices: dev1 and dev2 in VLAN 10 (`users`),
  dev3 and dev4 in VLAN 20 (`servers`). Each leases its address from
  `edge`.

Every device also has an out-of-band management port, `ether1`, in a
VRF of its own named `mgmt`. SSH and WinBox listen only there, so you
can always get in, whatever you do to the dataplane. RoMON runs on
every device too.

`checks.routeros-lab` runs this lab in the Nix sandbox and proves each
of these: the management VRF, SSH and WinBox from the host, the leases,
routing between the VLANs, the way out, and RoMON.

## What you need

- Linux with KVM (`/dev/kvm`), and Nix.
- A checkout of nixidae: `git clone https://github.com/nixidae/nixidae`.
- About 1.5 GiB of free memory.
- WinBox (<https://mikrotik.com/download>) if you want a GUI. WinBox 4
  runs natively on Linux, Windows and macOS.

## Start and stop it

From the `vivarium` directory of nixidae:

```console
$ nix run --file . packages.vivarium -- up checks.routeros-lab
$ nix run --file . packages.vivarium -- down routeros-lab
```

`up` builds the lab, boots it, runs the checks, and then leaves every
device running. It exits when the lab is ready. `down` stops the lab.
The first `up` downloads the RouterOS image and builds for some minutes.
After that a start takes about two minutes. Most of that time is the
checks.

With `vivarium` on your `PATH` (`nix profile add --file . packages.vivarium`)
the commands are `vivarium up checks.routeros-lab` and
`vivarium down routeros-lab`. `vivarium ps` shows what runs. Add
`--daemonize` to `up` to keep the lab running after you close the
terminal.

Each start begins from a clean lab: the devices do not keep your
changes, or any file, after `down`. Save your work on your own computer
before you stop the lab. For example, for `edge`:

```console
$ ssh -p 20001 admin@127.0.0.1 /export file=mywork
$ scp -P 20001 admin@127.0.0.1:mywork.rsc .
```

To load it again after the next `up`, copy it back with
`scp -P 20001 mywork.rsc admin@127.0.0.1:` and run
`/import file-name=mywork.rsc` on the device.

## Get in

Log in as `admin` with the password `vivarium` on every device.

| Device | Role | VLAN | Management address | SSH | WinBox |
| --- | --- | --- | --- | --- | --- |
| `dev1` | device | 10 | `10.0.2.15` | `ssh -p 20011 admin@127.0.0.1` | `127.0.0.1:21011` |
| `dev2` | device | 10 | `10.0.2.16` | `ssh -p 20012 admin@127.0.0.1` | `127.0.0.1:21012` |
| `dev3` | device | 20 | `10.0.2.17` | `ssh -p 20013 admin@127.0.0.1` | `127.0.0.1:21013` |
| `dev4` | device | 20 | `10.0.2.18` | `ssh -p 20014 admin@127.0.0.1` | `127.0.0.1:21014` |
| `edge` | router | - | `10.0.2.19` | `ssh -p 20001 admin@127.0.0.1` | `127.0.0.1:21001` |
| `switch` | switch | - | `10.0.2.20` | `ssh -p 20002 admin@127.0.0.1` | `127.0.0.1:21002` |

Each device has a number, NN: `edge` is 01, `switch` 02, and `dev1` to
`dev4` are 11 to 14. Its SSH port is 200NN and its WinBox port 210NN.

- **SSH**: run the command in the table, for example
  `ssh -p 20001 admin@127.0.0.1` for `edge`.
- **WinBox**: type the address in the table, such as `127.0.0.1:21001`,
  in "Connect To", with user `admin` and password `vivarium`.
- **RoMON**: connect WinBox to one device, such as `edge`. Then choose
  "Connect To RoMON" and pick any other device in the list. RoMON works
  at layer 2, so it reaches a device that has no IP address at all. It
  runs on every port: over the management network each device is one
  hop away, and over the dataplane alone two hops, through `switch`.

The ports listen on `127.0.0.1`, your own computer only. If a port is
already taken by another program, `up` fails and names the port.

If the lab runs on another computer, forward the ports over SSH. For
example, for WinBox on `edge` and `switch`:

```console
$ ssh -L 21001:127.0.0.1:21001 -L 21002:127.0.0.1:21002 you@labserver
```

## The network

```text
                          the internet
                               |  through your computer
                               |
             +-----------------+--------------------+
             | gateway (NixOS, the vivarium router) |
             |   wan   100.64.0.1/30                |
             |   mgmt  10.0.2.2/24, a bridge, DHCP  |<--- your computer:
             +------+---------------------+---------+      SSH and WinBox
                    | wan                 :              on 127.0.0.1
                    |                     : mgmt (out of band):
       100.64.0.2/30| wan                 : every ether1, VRF "mgmt"
             +------+------+              :
             |    edge     | ether1 ......:
             |  NAT, DHCP, |              :
             |  VLAN 10+20 |              :
             +------+------+              :
                    | trunk               :
                    | VLAN 10 and 20,     :
                    | tagged              :
             +------+------+              :
             |   switch    | ether1 ......:
             +-+---+---+---+              :
     port1     |   |   |   |    port4     :
         +-----+   |   |   +-----+        :
         |   port2 |   | port3   |        :
         |     +---+   +---+     |        :
       lan   lan         lan   lan        :
     +-----+ +-----+   +-----+ +-----+    :
     |dev1 | |dev2 |   |dev3 | |dev4 |    :
     |VLAN | |VLAN |   |VLAN | |VLAN |    :
     | 10  | | 10  |   | 20  | | 20  |    :
     +--+--+ +--+--+   +--+--+ +--+--+    :
        :.......:.........:.......:.......:
                ether1 of each device
```

`topology.dot` draws the same with Graphviz. To get it as a picture,
run `nix build --file . examples.routeros-lab.drawing` and open
`result/topology.svg`, or run `dot -Tsvg topology.dot > topology.svg`.

| Network | Addresses | Where |
| --- | --- | --- |
| mgmt | `10.0.2.0/24`, gateway `10.0.2.2` | every `ether1`, in VRF `mgmt` |
| wan | `100.64.0.0/30`: gateway `.1`, edge `.2` | `edge`'s `wan` port |
| VLAN 10, `users` | `192.168.10.0/24`, gateway `192.168.10.1` | dev1, dev2 |
| VLAN 20, `servers` | `192.168.20.0/24`, gateway `192.168.20.1` | dev3, dev4 |

On every device, the interfaces have the names in the drawing: `ether1`
is management, and `wan`, `trunk`, `port1` to `port4` and `lan` are the
dataplane.

## The vivarium parts

vivarium starts virtual machines for tests and labs: "guests". This lab
uses four of its ideas.

- **The router guest (`gateway`).** A small NixOS machine that vivarium
  adds to a run with `router.enable`. Every other guest's first network
  card (its "uplink") is a port on a bridge in the router, so all the
  uplinks share one network, `10.0.2.0/24`. The router gives each guest
  a fixed address there by DHCP, and carries their connections out to
  the internet. In this lab that network is the management network: it
  is what each device's `ether1` connects to. Here it has the name
  `gateway` (`router.name`).
- **A router network (`wan`).** A segment with `segments.<name>.router`
  makes the router a member of that segment too, with its own address
  and its own routing table (a VRF). Traffic on it to the outside goes
  out through the host, as on the uplink, but nothing crosses between
  the networks. Here it is `edge`'s way out: the dataplane does not use
  the management network.
- **Segments (`trunk`, `dev1` ... `dev4`).** A segment is a cable, or a
  switch when it has three members or more, made on your computer. Each
  guest's `vivarium.interfaces.<name>` puts a network card on a segment,
  with that name inside the guest.
- **Inbound ports.** `vivarium.inbound` makes a port on your computer
  lead to a port in a guest. This lab asks for SSH (22) and WinBox
  (8291) on each device.

RouterOS runs its own kernel, so vivarium drives it through its serial
console. A run applies each device's configuration, which is written in
`default.nix` as RouterOS commands, from a small disk at first boot.

## The files

| File | What it holds |
| --- | --- |
| `topology.nix` | Every device, cable, address and port. Change the lab here. |
| `default.nix` | The vivarium test: the guests and each device's RouterOS configuration. |
| `phases/` | The checks the lab runs at start: `management.py`, `dataplane.py`, `romon.py`. |
| `topology.dot` | The drawing. `dot.nix` writes it from `topology.nix`; `drawing.nix` makes it an SVG and a PNG. |
| `render.nix` | The text of `topology.dot` and of the device table in "Get in". Evaluation fails when `topology.dot` or that table no longer matches `topology.nix`. The text drawing and the network table are written by hand. |

After a change to `topology.nix`, write the drawing again from the
`vivarium` directory:

```console
$ nix eval --raw --file examples/routeros-lab/dot.nix > examples/routeros-lab/topology.dot
```

## Exercises

1. Log in to `dev1` and find its address on `lan` (`/ip address print`).
   Ping `dev3`. Which device routes the packets, and why?
2. On `edge`, look at the NAT rule (`/ip firewall nat print`). Disable
   it. What still works from `dev1`, and what does not?
3. On `switch`, move `port2` into VLAN 20. Which address does `dev2`
   get after `/ip dhcp-client renew [find interface=lan]`?
4. On `edge`, disable `trunk`. Can you still log in to `dev1`? Why?
5. Add a VLAN 30 for a new network: on `edge` (an interface, an address,
   a DHCP server) and on `switch` (bridge VLAN entries).
6. Use RoMON from `edge` to reach `dev4`, then remove `dev4`'s
   management address. Can you still reach it?

## Limits

- An unlicensed CHR moves at most 1 Mbit/s on each interface. That is
  enough for SSH, WinBox and ping, not for speed tests.
- A device reaches the internet only when your computer does.
- The lab needs KVM: it does not run on macOS.
