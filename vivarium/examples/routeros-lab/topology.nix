/*
  The lab's topology: one place for every device, cable, address and
  host port. default.nix builds the guests from it, dot.nix draws
  topology.dot from it, and check.py holds the running lab to it.
*/
{ lib }:
let
  uplink = import ../../nix/uplink.nix;

  # Each device has a number NN; its host ports on 127.0.0.1 are SSH
  # 200NN and WinBox 210NN. A new device takes a new number, so no
  # other device's ports move.
  ports = number: {
    inherit number;
    ssh = 20000 + number;
    winbox = 21000 + number;
  };

  devices = {
    edge = ports 1 // {
      role = "router";
    };
    switch = ports 2 // {
      role = "switch";
    };
  }
  // lib.listToAttrs (
    lib.imap1 (
      n: vlan:
      lib.nameValuePair "dev${toString n}" (
        ports (10 + n)
        // {
          role = "device";
          inherit vlan;
          port = "port${toString n}";
        }
      )
    ) devicesVlans
  );

  # dev1 and dev2 in VLAN 10, dev3 and dev4 in VLAN 20.
  devicesVlans = [
    10
    10
    20
    20
  ];

  # mkTest numbers the guests in the order of their names; the router
  # is not one of them. A guest's management address is the uplink's
  # address for its number.
  names = lib.attrNames devices;
  mgmt = lib.listToAttrs (
    lib.imap0 (index: name: lib.nameValuePair name (uplink.address index)) names
  );
in
{
  inherit devices;

  # The vivarium router: the NixOS guest that serves management and
  # carries the dataplane to the host.
  gateway = "gateway";

  # The management network: every device's ether1, in the `mgmt` VRF.
  management = {
    inherit (uplink) subnet gateway;
    addresses = mgmt;
  };

  # The dataplane's way out: a /30 between the gateway and edge.
  wan = {
    gateway = "100.64.0.1/30";
    edge = "100.64.0.2/30";
  };

  # Every cable carries what real Ethernet carries: no port takes an MTU
  # above this. vivarium's own default is a 65000-byte MTU, and on it a
  # 9000-byte ping crosses the switch.
  mtu = 1500;

  vlans = {
    "10" = {
      name = "users";
      gateway = "192.168.10.1";
      network = "192.168.10.0/24";
      pool = "192.168.10.100-192.168.10.199";
    };
    "20" = {
      name = "servers";
      gateway = "192.168.20.1";
      network = "192.168.20.0/24";
      pool = "192.168.20.100-192.168.20.199";
    };
  };

  /*
    Every cable: a vivarium segment of two members, by name. `a` and `b`
    are `{ device; port; }`; the port is the interface's name in RouterOS.
  */
  cables = {
    wan = {
      a = {
        device = "gateway";
        port = "wan";
      };
      b = {
        device = "edge";
        port = "wan";
      };
    };
    trunk = {
      a = {
        device = "edge";
        port = "trunk";
      };
      b = {
        device = "switch";
        port = "trunk";
      };
    };
  }
  // lib.mapAttrs' (
    name: device:
    lib.nameValuePair name {
      a = {
        device = "switch";
        inherit (device) port;
      };
      b = {
        device = name;
        port = "lan";
      };
    }
  ) (lib.filterAttrs (_: device: device.role == "device") devices);
}
