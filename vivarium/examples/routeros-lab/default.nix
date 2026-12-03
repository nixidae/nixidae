/*
  A RouterOS lab for learning networking: a NixOS gateway, an edge
  router, a VLAN switch and four devices, each with out-of-band
  management in a VRF. See ./README.md; ./topology.nix holds the facts.
*/
{
  mkTest,
  lib,
  vivarium,
  images,
  hostPkgs,
}:
let
  topology = import ./topology.nix { inherit lib; };
  inherit (topology) devices vlans;
  rendered = import ./render.nix { inherit lib; };

  # The interfaces a device has on the dataplane, from the cables.
  ports =
    name:
    lib.listToAttrs (
      lib.concatLists (
        lib.mapAttrsToList (
          segment: cable:
          map (end: lib.nameValuePair end.port { inherit segment; }) (
            lib.filter (end: end.device == name) [
              cable.a
              cable.b
            ]
          )
        ) topology.cables
      )
    );

  # Every device: ether1 is management, in the `mgmt` VRF with its
  # lease from the gateway. SSH and WinBox listen there alone. RoMON
  # runs on every port.
  common = name: ''
    /system identity set name=${name}
    /ip vrf add name=mgmt interfaces=ether1
    /ip dhcp-client set [find interface=ether1] use-peer-dns=no use-peer-ntp=no
    /ip service set ssh vrf=mgmt
    /ip service set winbox vrf=mgmt
    /ip service disable telnet,ftp,www,api,api-ssl
    /tool romon set enabled=yes
  '';

  vlanList = lib.mapAttrsToList (id: vlan: vlan // { inherit id; }) vlans;

  roles = {
    router = _: ''
      /ip route add dst-address=0.0.0.0/0 gateway=${lib.head (lib.splitString "/" topology.wan.gateway)}
      /ip firewall nat add chain=srcnat out-interface=wan action=masquerade comment="the lab's way out"
      /ip dns set servers=1.1.1.1,8.8.8.8 allow-remote-requests=yes
      ${lib.concatMapStrings (vlan: ''
        /interface vlan add name=vlan${vlan.id} vlan-id=${vlan.id} interface=trunk comment=${vlan.name}
        /ip address add address=${vlan.gateway}/24 interface=vlan${vlan.id}
        /ip pool add name=${vlan.name} ranges=${vlan.pool}
        /ip dhcp-server add name=${vlan.name} interface=vlan${vlan.id} address-pool=${vlan.name} disabled=no
        /ip dhcp-server network add address=${vlan.network} gateway=${vlan.gateway} dns-server=${vlan.gateway}
      '') vlanList}
    '';

    # Ports on one bridge, VLAN filtering last: the trunk carries both
    # VLANs tagged, each device port one VLAN untagged.
    switch =
      _:
      let
        access = lib.filterAttrs (_: device: device.role == "device") devices;
        portsIn =
          id: lib.mapAttrsToList (_: d: d.port) (lib.filterAttrs (_: d: toString d.vlan == id) access);
      in
      ''
        /interface bridge add name=bridge vlan-filtering=no
        /interface bridge port add bridge=bridge interface=trunk frame-types=admit-only-vlan-tagged
        ${lib.concatStrings (
          lib.mapAttrsToList (_: d: ''
            /interface bridge port add bridge=bridge interface=${d.port} pvid=${toString d.vlan} frame-types=admit-only-untagged-and-priority-tagged
          '') access
        )}
        ${lib.concatMapStrings (vlan: ''
          /interface bridge vlan add bridge=bridge vlan-ids=${vlan.id} tagged=trunk untagged=${lib.concatStringsSep "," (portsIn vlan.id)}
        '') vlanList}
        /interface bridge set bridge vlan-filtering=yes
      '';

    device = _: ''
      /ip dhcp-client add interface=lan disabled=no
    '';
  };

  node = name: device: {
    imports = [ vivarium.kinds.routeros ];
    # RouterOS needs little; the kind's default is 256M.
    vivarium.memory = "128M";
    vivarium.routeros = images.routeros-chr // {
      config = common name + roles.${device.role} device;
    };
    vivarium.interfaces = lib.recursiveUpdate (ports name) (
      lib.optionalAttrs (name == "edge") { wan.addresses = [ topology.wan.edge ]; }
    );
    vivarium.inbound = [
      {
        guest = 22;
        host = device.ssh;
      }
      {
        guest = 8291;
        host = device.winbox;
      }
    ];
  };
in
assert lib.assertMsg (builtins.readFile ./topology.dot == rendered.dot)
  "examples/routeros-lab/topology.dot differs from topology.nix; write it again with dot.nix (README.md, \"The files\").";
assert lib.assertMsg (lib.hasInfix rendered.table (builtins.readFile ./README.md))
  "examples/routeros-lab/README.md: the device table differs from topology.nix. Its rows are:\n${rendered.table}";
mkTest {
  name = "routeros-lab";
  backend = "qemu";
  router = {
    enable = true;
    name = topology.gateway;
  };
  segments.wan.router = {
    address = topology.wan.gateway;
    dhcp = false;
  };
  nodes = lib.mapAttrs node devices;

  pythonPath = [ ./lib ];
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
    dataplane = {
      script = ./phases/dataplane.py;
      after = [ "boot" ];
      description = "the devices lease in their VLANs, reach each other through edge, and reach the host";
    };
    romon = {
      script = ./phases/romon.py;
      after = [ "management" ];
      description = "edge reaches every device over RoMON";
    };
  };
}
