/*
  A RouterOS lab for learning networking: a NixOS gateway, an edge
  router, a switch and four devices, each with out-of-band management in
  a VRF. See ./README.md; ./topology.nix holds the facts.

  The lab starts with management only: the dataplane is the course's
  work (./course). A caller adds phases with `extraPhases`, and their
  modules with `extraPythonPath`.
*/
{
  mkTest,
  lib,
  vivarium,
  images,
  hostPkgs,
  name ? "routeros-lab",
  extraPhases ? { },
  extraPythonPath ? [ ],
}:
let
  topology = import ./topology.nix { inherit lib; };
  inherit (topology) devices;
  rendered = import ./render.nix { inherit lib; };
  providers = import ./providers.nix { inherit lib topology; };

  # The interfaces a device has on the dataplane, from the cables.
  ports =
    device:
    lib.listToAttrs (
      lib.concatLists (
        lib.mapAttrsToList (
          segment: cable:
          map (end: lib.nameValuePair end.port { inherit segment; }) (
            lib.filter (end: end.device == device) [
              cable.a
              cable.b
            ]
          )
        ) topology.cables
      )
    );

  # Every device: ether1 is management, in the `mgmt` VRF with its
  # lease from the gateway. SSH and WinBox listen there alone. RoMON
  # runs on every port of the company's devices.
  management =
    device:
    ''
      /system identity set name=${device}
      /ip vrf add name=mgmt interfaces=ether1
      /ip dhcp-client set [find interface=ether1] use-peer-dns=no use-peer-ntp=no
      /ip service set ssh vrf=mgmt
      /ip service set winbox vrf=mgmt
      /ip service disable telnet,ftp,www,api,api-ssl
    ''
    # A provider lets no customer in at layer 2.
    + lib.optionalString (devices.${device}.role != "provider") ''
      /tool romon set enabled=yes
    '';

  node = device: ports': {
    imports = [ vivarium.kinds.routeros ];
    # RouterOS needs little; the kind's default is 256M.
    vivarium.memory = "128M";
    vivarium.routeros = images.routeros-chr // {
      config = management device + providers.${device} or "";
    };
    vivarium.interfaces = ports device;
    vivarium.inbound = [
      {
        guest = 22;
        host = ports'.ssh;
      }
      {
        guest = 8291;
        host = ports'.winbox;
      }
    ];
  };
in
assert lib.assertMsg (builtins.readFile ./topology.dot == rendered.dot)
  "examples/routeros-lab/topology.dot differs from topology.nix; write it again with dot.nix (README.md, \"The files\").";
assert lib.assertMsg (lib.hasInfix rendered.table (builtins.readFile ./README.md))
  "examples/routeros-lab/README.md: the device table differs from topology.nix. Its rows are:\n${rendered.table}";
mkTest {
  inherit name;
  backend = "qemu";
  router = {
    enable = true;
    name = topology.gateway;
  };
  segments = lib.mapAttrs (_: _: { inherit (topology) mtu; }) topology.cables // {
    wan = {
      inherit (topology) mtu;
      router = {
        address = topology.wan.gateway;
        dhcp = false;
      };
    };
  };
  nodes = lib.mapAttrs node devices;

  pythonPath = [ ./lib ] ++ extraPythonPath;
  settings = {
    inherit topology;
    sshpass = lib.getExe hostPkgs.sshpass;
    ssh = lib.getExe' hostPkgs.openssh "ssh";
  };
  phases = {
    management = {
      script = ./phases/management.py;
      after = [ "boot" ];
      description = "each device's ether1 is in the mgmt VRF, and SSH and WinBox answer from the host";
    };
    cabling = {
      script = ./phases/cabling.py;
      after = [ "boot" ];
      description = "each dataplane port sees the neighbour topology.nix says it is cabled to, and takes no MTU above the cable's";
    };
    providers = {
      script = ./phases/providers.py;
      after = [ "cabling" ];
      description = "the providers' BGP sessions between each other are up, and each has a route to the others' networks";
    };
    romon = {
      script = ./phases/romon.py;
      after = [
        "management"
        "cabling"
      ];
      description = "edge reaches every device over RoMON";
    };
  }
  // extraPhases;
}
