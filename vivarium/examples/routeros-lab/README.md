# A RouterOS lab for learning networks

Nine MikroTik RouterOS devices (CHR, the virtual machine edition) behind
a NixOS gateway, each on your own computer:

- `edge`, to become the router: the way out to the internet.
- `switch`, to become the switch.
- `dev1` to `dev4`, the devices.
- `isp1`, `isp2` and `transit`: two internet providers and the internet
  behind them, for the BGP assignments. They come configured, as a
  provider's routers do; `providers.nix` holds their configuration.

The lab starts with every cable in place and nothing else on the
dataplane: no bridge, no address, no route. You build the network
yourself, step by step, in
[the course](https://github.com/nixidae/nixidae/tree/main/vivarium/examples/routeros-lab/course).

Every device has an out-of-band management port, `ether1`, in a VRF of
its own named `mgmt`. SSH and WinBox listen only there, so you can get
in from the first minute, whatever you do to the dataplane. RoMON runs
on every device but the providers too.

`checks.routeros-lab` runs this lab in the Nix sandbox and proves the
starting state: the management VRF, SSH and WinBox from the host, each
cable where the drawing says it is, the providers' BGP sessions, and
RoMON.

## What you need

- Linux with KVM (`/dev/kvm`), and Nix.
- A checkout of nixidae: `git clone https://github.com/nixidae/nixidae`.
- About 2 GiB of free memory.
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

There are two ways to put `vivarium` on your `PATH`:

- With direnv (<https://direnv.net>), run `direnv allow` once in the
  `vivarium` directory. `vivarium` is then on your `PATH` in that
  directory and in every directory below it.
- For every directory: `nix profile add --file . packages.vivarium`.

Then the commands are `vivarium up checks.routeros-lab` and
`vivarium down routeros-lab`. `vivarium ps` shows what runs. Add
`--daemonize` to `up` to keep the lab running after you close the
terminal.

This directory's `default.nix` is a function that vivarium calls, so
`nix repl --file .` here stops with "cannot evaluate a function". To
read the lab in a REPL, evaluate the `vivarium` directory instead:
`nix repl --file ../..`, then `checks.routeros-lab`.

Each start begins from a clean lab: the devices do not keep your
changes, or any file, after `down`. Keep a log of the commands you type
(the course says how), and paste it in again after the next `up`.

To keep a device's whole configuration for reference, export it and
copy it to your own computer. For example, for `edge`:

```console
$ ssh -p 20001 admin@127.0.0.1 /export file=mywork
$ scp -P 20001 admin@127.0.0.1:mywork.rsc .
```

An export does not load into a fresh lab as it is: it holds the lab's
own management lines too, and `/import` stops at the first line that
exists already. Take your own lines from it.

## Get in

Log in as `admin` with the password `vivarium` on every device.

| Device | Role | VLAN (planned) | Management address | SSH | WinBox |
| --- | --- | --- | --- | --- | --- |
| `dev1` | device | 10 | `10.0.2.15` | `ssh -p 20011 admin@127.0.0.1` | `127.0.0.1:21011` |
| `dev2` | device | 10 | `10.0.2.16` | `ssh -p 20012 admin@127.0.0.1` | `127.0.0.1:21012` |
| `dev3` | device | 20 | `10.0.2.17` | `ssh -p 20013 admin@127.0.0.1` | `127.0.0.1:21013` |
| `dev4` | device | 20 | `10.0.2.18` | `ssh -p 20014 admin@127.0.0.1` | `127.0.0.1:21014` |
| `edge` | router | - | `10.0.2.19` | `ssh -p 20001 admin@127.0.0.1` | `127.0.0.1:21001` |
| `isp1` | provider | - | `10.0.2.20` | `ssh -p 20021 admin@127.0.0.1` | `127.0.0.1:21021` |
| `isp2` | provider | - | `10.0.2.21` | `ssh -p 20022 admin@127.0.0.1` | `127.0.0.1:21022` |
| `switch` | switch | - | `10.0.2.22` | `ssh -p 20002 admin@127.0.0.1` | `127.0.0.1:21002` |
| `transit` | provider | - | `10.0.2.23` | `ssh -p 20020 admin@127.0.0.1` | `127.0.0.1:21020` |

Each device has a number, NN: `edge` is 01, `switch` 02, `dev1` to
`dev4` are 11 to 14, and `transit`, `isp1` and `isp2` are 20 to 22.
Its SSH port is 200NN and its WinBox port 210NN.

- **SSH**: run the command in the table, for example
  `ssh -p 20001 admin@127.0.0.1` for `edge`.
- **WinBox**: type the address in the table, such as `127.0.0.1:21001`,
  in "Connect To", with user `admin` and password `vivarium`.
- **RoMON**: connect WinBox to one device, such as `edge`. Then choose
  "Connect To RoMON" and pick any other device in the list. RoMON works
  at layer 2, so it reaches a device that has no IP address at all. It
  runs on every port: over the management network each device is one
  hop away, and over the dataplane alone two hops, through `switch`.
  The providers run no RoMON: a provider lets no customer in at layer 2.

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
             |  (router)   |              :
             +------+------+              :
                    | trunk               :
                    |                     :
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

`edge` has two more ports, `isp1` and `isp2`, to the providers. The
providers' `ether1` is on the management network too.

```text
                        +--------------------+
                        |      transit       |  "the internet"
                        |     AS 64500       |  198.51.100.0/24
                        +--+--------------+--+  203.0.113.0/24
                      isp1 |              | isp2
            100.65.11.0/30 |              | 100.65.12.0/30
                   transit |              | transit
                    +------+-----+        +-----+------+
     198.18.1.0/24  |    isp1    |  peer  |    isp2    |  198.18.2.0/24
                    |  AS 64501  +--------+  AS 64502  |
                    +------+-----+ 100.65 +-----+------+
                           |       .3.0/30      |
                  customer |                    | customer
             100.65.1.0/30 |                    | 100.65.2.0/30
                      isp1 |                    | isp2
                           +-------+    +-------+
                                   |    |
                               +---+----+---+
                               |    edge    |  the company:
                               +------------+  AS 65010, 192.0.2.0/24
```

`topology.dot` draws the same with Graphviz. To get it as a picture,
run `nix build --file . examples.routeros-lab.drawing` and open
`result/topology.svg`, or run `dot -Tsvg topology.dot > topology.svg`.

The drawing shows each device's planned VLAN. At the start only the
management network has addresses; the course builds the rest.

| Network | Addresses | Where | At the start |
| --- | --- | --- | --- |
| mgmt | `10.0.2.0/24`, gateway `10.0.2.2` | every `ether1`, in VRF `mgmt` | up |
| wan | `100.64.0.0/30`: gateway `.1`, edge `.2` | `edge`'s `wan` port | the gateway's end only |
| VLAN 10, `users` | `192.168.10.0/24`, gateway `192.168.10.1` | dev1, dev2 | planned, assignment 4 |
| VLAN 20, `servers` | `192.168.20.0/24`, gateway `192.168.20.1` | dev3, dev4 | planned, assignment 4 |
| the company | `192.0.2.0/24`, AS 65010 | `edge` | planned, assignment 9 |
| edge to isp1 | `100.65.1.0/30`: isp1 `.1`, edge `.2` | `edge`'s `isp1` port | isp1's end only |
| edge to isp2 | `100.65.2.0/30`: isp2 `.1`, edge `.2` | `edge`'s `isp2` port | isp2's end only |
| between the providers | `100.65.3.0/30`, `100.65.11.0/30`, `100.65.12.0/30` | the providers | up, with BGP |

On every device, the interfaces have the names in the drawings: `ether1`
is management, and `wan`, `trunk`, `port1` to `port4`, `lan`, `isp1`,
`isp2`, `customer`, `peer` and `transit` are the dataplane.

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
console. A run applies each device's starting configuration, which is
written in `default.nix` as RouterOS commands, from a small disk at
first boot: its name, the management VRF, the services, and RoMON. A
provider also gets its addresses, BGP and routing policy from
`providers.nix`.

## The files

| File | What it holds |
| --- | --- |
| `topology.nix` | Every device, cable, address and port. Change the lab here. |
| `default.nix` | The vivarium test: the guests and each device's starting configuration. |
| `providers.nix` | The providers' starting configuration: addresses, BGP sessions and routing policy. |
| `phases/` | The checks the lab runs at start: `management.py`, `cabling.py`, `providers.py`, `romon.py`. |
| `course/` | The course: prereads and assignments. |
| `topology.dot` | The drawing. `dot.nix` writes it from `topology.nix`; `drawing.nix` makes it an SVG and a PNG. |
| `render.nix` | The text of `topology.dot` and of the device table in "Get in". Evaluation fails when `topology.dot` or that table no longer matches `topology.nix`. The text drawing and the network table are written by hand. |

After a change to `topology.nix`, write the drawing again from the
`vivarium` directory:

```console
$ nix eval --raw --file examples/routeros-lab/dot.nix > examples/routeros-lab/topology.dot
```

## The course

[`course/`](https://github.com/nixidae/nixidae/tree/main/vivarium/examples/routeros-lab/course)
holds five prereads (layer 2, layer 3, layer 4 with firewalls and NAT,
tunnels and VRFs, BGP) and thirteen assignments. Each assignment builds
on the one before: get in, the switch, the router and NAT, VLANs and
DHCP, a stateful firewall, WireGuard, a VRF, MTU, and five on BGP.

## Limits

- Every dataplane cable is 1500 bytes, as real Ethernet is
  (`mtu` in `topology.nix`): no port takes a bigger MTU. vivarium's own
  default is 65000, and on it a 9000-byte ping crosses the switch.
- An unlicensed CHR moves at most 1 Mbit/s on each interface. That is
  enough for SSH, WinBox and ping, not for speed tests.
- A device reaches the internet only when your computer does.
- The lab needs KVM: it does not run on macOS.
