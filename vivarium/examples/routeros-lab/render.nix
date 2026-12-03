/*
  What the lab's documents say about topology.nix: the text of
  topology.dot, and the README's table of devices. default.nix fails
  evaluation when either file differs from these.
*/
{ lib }:
let
  topology = import ./topology.nix { inherit lib; };
  inherit (topology) devices management wan;

  # `edge` and `node` are DOT keywords: every ID is quoted.
  id = name: ''"${name}"'';

  label =
    name: device:
    lib.concatStringsSep "\\n" (
      [ "${name} (${device.role})" ]
      ++ lib.optional (device ? vlan) "VLAN ${toString device.vlan}"
      ++ lib.optional (name == "edge") "wan ${wan.edge}"
      ++ [
        "ether1 ${management.addresses.${name}} (mgmt)"
        "ssh 127.0.0.1:${toString device.ssh}"
        "winbox 127.0.0.1:${toString device.winbox}"
      ]
    );

  cable =
    _: c:
    "  ${id c.a.device} -> ${id c.b.device} [taillabel = \"${c.a.port}\", headlabel = \"${c.b.port}\"];\n";
in
{
  dot = ''
    // The RouterOS lab, drawn from topology.nix by dot.nix. Solid lines
    // are dataplane cables, dashed lines out-of-band management.
    //   dot -Tsvg topology.dot > topology.svg
    digraph routeros_lab {
      node [shape = box, style = rounded, fontname = "sans-serif"];
      edge [dir = none, fontname = "sans-serif", fontsize = 10];

      "host" [label = "your computer\nSSH and WinBox on 127.0.0.1", shape = plain];
      "internet" [label = "the internet", shape = plain];
      "gateway" [label = "gateway (NixOS, the vivarium router)\nwan ${wan.gateway}\nmgmt ${management.gateway}"];
      "mgmt" [label = "mgmt bridge on the gateway\n${management.subnet}", shape = ellipse, style = dashed];

    ${lib.concatStrings (
      lib.mapAttrsToList (name: device: "  ${id name} [label = \"${label name device}\"];\n") devices
    )}
      "host" -> "gateway" [label = "vivarium's egress", style = bold];
      "gateway" -> "internet" [label = "through the host", style = bold];
      "gateway" -> "mgmt" [style = dashed];
    ${lib.concatStrings (lib.mapAttrsToList cable topology.cables)}
    ${
      lib.concatStrings (
        map (name: "  ${id name} -> \"mgmt\" [taillabel = \"ether1\", style = dashed];\n") (
          lib.attrNames devices
        )
      )
    }}
  '';

  # One row per device, as the README's table has it.
  table = lib.concatStrings (
    lib.mapAttrsToList (
      name: device:
      "| `${name}` | ${device.role} | ${
        if device ? vlan then toString device.vlan else "-"
      } | `${management.addresses.${name}}` | `ssh -p ${toString device.ssh} admin@127.0.0.1` | `127.0.0.1:${toString device.winbox}` |\n"
    ) devices
  );
}
