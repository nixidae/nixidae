/*
  Slow and long links (nixidae/nixidae#1691).

  A link is a guest's cable. Each device in `vivarium.netdevs` whose link
  does something gets a unit that runs `vivarium-link apply <device>`
  (pkgs/vivarium-agent/vivarium_agent/link.py), which makes the tc
  commands. A phase's `Machine.link` runs the same program, so a link set
  at run time is the same link as one set here. Each direction gets the
  delay, so two guests with links of 20 and 30 ms see 100 ms between them.

  The router's port to a guest carries that guest's uplink link with its
  directions swapped (modules/router.nix), so a guest of any kind behind
  the router gets one; this module only ever shapes its own devices.
*/
{
  config,
  lib,
  pkgs,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.vivarium;
  tool = lib.getExe' config.system.build.vivariumAgentPackage "vivarium-link";

  towards =
    link: side:
    lib.genAttrs [ "delay" "jitter" "loss" "rate" ] (
      name: if link.${side}.${name} != null then link.${side}.${name} else link.${name}
    );

  shapes =
    link:
    lib.any (side: lib.any (value: value != null) (lib.attrValues (towards link side))) [
      "send"
      "receive"
    ];

  shaped = lib.filter (dev: shapes dev.link) (lib.attrValues cfg.netdevs);

  /**
    The oneshot that shapes `dev`, a `vivarium.netdevs` entry.
  */
  unit =
    dev:
    let
      ready = lib.optional (dev.ready != null) dev.ready;
    in
    lib.nameValuePair "vivarium-link-${dev.name}" {
      description = "The cable of ${dev.name}";
      after = ready;
      bindsTo = ready;
      # Before the target the agent's readiness waits for, so a phase
      # never runs on an unshaped link.
      before = [ "multi-user.target" ];
      wantedBy = ready ++ [ "multi-user.target" ];
      path = [ pkgs.iproute2 ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${tool} apply ${dev.name}";
        ExecStop = "${tool} clear ${dev.name}";
      };
    };

  # Each link a person sets, by the option that sets it.
  declared = [
    {
      option = "uplink";
      inherit (cfg.uplink) link;
    }
  ]
  ++ lib.mapAttrsToList (name: one: {
    option = "interfaces.${name}";
    inherit (one) link;
  }) cfg.interfaces;
in
{
  options.vivarium.uplink = {
    link = mkOption {
      type = import ./link-type.nix lib;
      default = { };
      example = {
        delay = "50ms";
        rate = "20mbit";
      };
      description = ''
        The uplink's (`vec0`) cable: delay, loss and a rate in each
        direction, or in one with `send` and `receive`. Behind the router,
        the router shapes its port to this guest, so the guest's kind does
        not matter, and traffic to another guest behind the router crosses
        both guests' cables. The router holds the delayed frames in its
        memory: raise its `vivarium.memory` for a long, fast link.
      '';
    };
    port = mkOption {
      type = types.str;
      internal = true;
      readOnly = true;
      default = "g${toString cfg.index}";
      description = ''
        The router's device to this guest's uplink, when the guest sits
        behind the router: its index, so the name fits in 15 characters.
        A template's evaluation index is no node's.
      '';
    };
  };

  config = lib.mkMerge [
    {
      assertions = [
        {
          assertion = shaped != [ ] -> cfg.kind == "nixos";
          message = "vivarium: ${config.networking.hostName} is a ${cfg.kind} guest, which cannot shape its own device; only the uplink of a guest behind the router takes a link.";
        }
        {
          # Each instance of a template joins one hub port on the router.
          assertion = !(cfg.template && cfg.uplink.proxy == "router" && shapes cfg.uplink.link);
          message = "vivarium: template ${config.networking.hostName} sets vivarium.uplink.link, but its instances share one port on the router.";
        }
      ]
      ++ map (
        { option, link }:
        {
          assertion =
            lib.all
              (
                side:
                let
                  one = towards link side;
                in
                one.jitter != null -> one.delay != null
              )
              [
                "send"
                "receive"
              ];
          message = "vivarium.${option}.link: a jitter needs a delay to vary, in the same direction.";
        }
      ) declared;
    }
    # Every NixOS guest can take a link at run time, so the program, its
    # devices and the IFB rule are there whether a link is declared or not.
    (lib.mkIf (cfg.kind == "nixos") {
      environment.etc."vivarium/netdevs.json".text = builtins.toJSON (
        lib.mapAttrs (_: dev: { inherit (dev) nic mtu link; }) cfg.netdevs
      );
      environment.systemPackages = [
        config.system.build.vivariumAgentPackage
        pkgs.iproute2
      ];
      systemd.services = lib.listToAttrs (map unit shaped);
      # An IFB device is tc's, not networkd's.
      systemd.network.networks."05-vivarium-ifb" = lib.mkIf config.systemd.network.enable {
        matchConfig.Kind = "ifb";
        linkConfig.Unmanaged = true;
      };
    })
  ];
}
