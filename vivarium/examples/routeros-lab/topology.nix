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
    # The providers: configured at start (providers.nix), as a real
    # provider's routers are. The course's BGP assignments are the
    # customer's side.
    transit = ports 20 // {
      role = "provider";
      as = 64500;
      # "The internet": the networks every provider reaches through it.
      networks = [
        "198.51.100.1/24"
        "203.0.113.1/24"
      ];
    };
    isp1 = ports 21 // {
      role = "provider";
      as = 64501;
      # Its other customers.
      networks = [ "198.18.1.1/24" ];
    };
    isp2 = ports 22 // {
      role = "provider";
      as = 64502;
      networks = [ "198.18.2.1/24" ];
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

  # The cables between the company and its providers, and between the
  # providers: each a /30 in 100.65.0.0/16, 100.65.<net>.0/30. `a` is
  # the upstream end and takes .1.
  providerLinks = {
    edge-isp1 = {
      net = 1;
      a = {
        device = "isp1";
        port = "customer";
      };
      b = {
        device = "edge";
        port = "isp1";
      };
    };
    edge-isp2 = {
      net = 2;
      a = {
        device = "isp2";
        port = "customer";
      };
      b = {
        device = "edge";
        port = "isp2";
      };
    };
    isp1-isp2 = {
      net = 3;
      a = {
        device = "isp1";
        port = "peer";
      };
      b = {
        device = "isp2";
        port = "peer";
      };
    };
    isp1-transit = {
      net = 11;
      a = {
        device = "transit";
        port = "isp1";
      };
      b = {
        device = "isp1";
        port = "transit";
      };
    };
    isp2-transit = {
      net = 12;
      a = {
        device = "transit";
        port = "isp2";
      };
      b = {
        device = "isp2";
        port = "transit";
      };
    };
  };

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

  # The company's own address space and AS, for the BGP assignments.
  company = {
    as = 65010;
    prefix = "192.0.2.0/24";
  };

  /*
    Every cable: a vivarium segment of two members, by name. `a` and `b`
    are `{ device; port; }`; the port is the interface's name in RouterOS.
    A cable to a provider also names each end's `address`: the provider
    has its end at start, and the customer's end is the plan.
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
  // lib.mapAttrs (
    _: link:
    let
      prefix = "100.65.${toString link.net}";
    in
    {
      a = link.a // {
        address = "${prefix}.1/30";
      };
      b = link.b // {
        address = "${prefix}.2/30";
      };
    }
  ) providerLinks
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
