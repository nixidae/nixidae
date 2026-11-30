/*
  Slow and long links (nixidae/nixidae#1691).

  A link is a guest's cable. Each device in `vivarium.netdevs` whose link
  does something gets, on what leaves it, netem for delay, jitter and
  loss, and a tbf under it for the rate, its latency the link's `buffer`.
  What arrives goes to an IFB device with a pair of its own. So each
  direction gets the delay, and two guests with links of 20 and 30 ms see
  100 ms between them.

  Not netem's own `rate`: its queue counts frames, not bytes. Sized for
  full frames, a few small ones fill it: measured, a ping under load was
  lost or waited 2.2 s. tbf queues bytes, for at most `buffer`.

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
  inherit (lib) mkOption;
  cfg = config.vivarium;
  ip = lib.getExe' pkgs.iproute2 "ip";
  tc = lib.getExe' pkgs.iproute2 "tc";

  # Each value for one direction: its own, else the value for both.
  towards =
    link: side:
    lib.genAttrs [ "delay" "jitter" "loss" "rate" ] (
      name: if link.${side}.${name} != null then link.${side}.${name} else link.${name}
    );

  shapes = link: side: lib.any (value: value != null) (lib.attrValues (towards link side));

  /**
    The tc commands for one direction of `link` (`send` or `receive`, as
    the device sees it) on what leaves `device`; empty when it does
    nothing.
  */
  qdiscs =
    device: mtu: link: side:
    let
      one = towards link side;
      netem =
        lib.optional (one.delay != null)
          "delay ${one.delay}${lib.optionalString (one.jitter != null) " ${one.jitter}"}"
        ++ lib.optional (one.loss != null) "loss ${one.loss}"
        ++ [ "limit ${toString link.limit}" ];
    in
    lib.optionals (shapes link side) (
      [
        "${tc} qdisc add dev ${device} root handle 1: netem ${lib.concatStringsSep " " netem}"
      ]
      # A burst of one frame, the Ethernet header included: tbf sends
      # nothing larger than its burst.
      ++
        lib.optional (one.rate != null)
          "${tc} qdisc add dev ${device} parent 1:1 handle 2: tbf rate ${one.rate} burst ${toString (mtu + 14)} latency ${link.buffer}"
    );

  linkShapes = link: shapes link "send" || shapes link "receive";

  shaped = lib.filter (dev: linkShapes dev.link) (lib.attrValues cfg.netdevs);

  /**
    The oneshot that shapes `dev`, a `vivarium.netdevs` entry.
  */
  unit =
    dev:
    let
      ifb = "ifb-n${toString dev.nic}";
      leaving = qdiscs dev.name dev.mtu dev.link "send";
      arriving = qdiscs ifb dev.mtu dev.link "receive";
      ready = lib.optional (dev.ready != null) dev.ready;
      clear = [
        "-${tc} qdisc del dev ${dev.name} ingress"
        "-${tc} qdisc del dev ${dev.name} root"
        "-${ip} link del ${ifb}"
      ];
    in
    lib.nameValuePair "vivarium-link-${dev.name}" {
      description = "The cable of ${dev.name}";
      after = ready;
      bindsTo = ready;
      # Before the target the agent's readiness waits for, so a phase
      # never runs on an unshaped link.
      before = [ "multi-user.target" ];
      wantedBy = ready ++ [ "multi-user.target" ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        # `add` after a clear, never `replace`: netem's `replace` keeps
        # arguments the new ones leave out, measured with `rate`.
        ExecStartPre = clear;
        ExecStart =
          leaving
          ++ lib.optionals (arriving != [ ]) (
            [
              "${ip} link add ${ifb} mtu ${toString dev.mtu} type ifb"
              "${ip} link set ${ifb} up"
            ]
            ++ arriving
            ++ [
              "${tc} qdisc add dev ${dev.name} handle ffff: ingress"
              "${tc} filter add dev ${dev.name} parent ffff: matchall action mirred egress redirect dev ${ifb}"
            ]
          );
        ExecStop = clear;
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
  options.vivarium.uplink.link = mkOption {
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

  config = lib.mkMerge [
    {
      assertions = [
        {
          assertion = shaped != [ ] -> cfg.kind == "nixos";
          message = "vivarium: ${config.networking.hostName} is a ${cfg.kind} guest, which cannot shape its own device; only the uplink of a guest behind the router takes a link.";
        }
        {
          # Each instance of a template joins one hub port on the router.
          assertion = !(cfg.template && cfg.uplink.proxy == "router" && linkShapes cfg.uplink.link);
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
    (lib.mkIf (shaped != [ ]) {
      systemd.services = lib.listToAttrs (map unit shaped);
      # An IFB device is tc's, not networkd's.
      systemd.network.networks."05-vivarium-ifb" = lib.mkIf config.systemd.network.enable {
        matchConfig.Kind = "ifb";
        linkConfig.Unmanaged = true;
      };
    })
  ];
}
