/*
  A guest's cable: `vivarium.uplink.link` and
  `vivarium.interfaces.<name>.link` (modules/link.nix). The top-level
  values apply in both directions; `send` and `receive` override them for
  one, as the guest sees it. Each value is tc-netem(8)'s own spelling.
*/
lib:
let
  inherit (lib) mkOption types;
  # tc(8)'s units, checked here so a typo fails the evaluation, not the
  # boot. `vivarium-link` checks a link set at run time with the same file.
  units = lib.importJSON ../pkgs/vivarium-agent/vivarium_agent/link_units.json;
  time = types.nullOr (types.strMatching "${units.number}${units.time}");
  percent = types.nullOr (types.strMatching "${units.number}${units.percent}");
  speed = types.nullOr (types.strMatching "${units.number}${units.speed}");

  conditions = where: {
    delay = mkOption {
      type = time;
      default = null;
      example = "50ms";
      description = "Delay ${where}. A round trip between two guests crosses each guest's cable twice.";
    };
    jitter = mkOption {
      type = time;
      default = null;
      example = "5ms";
      description = "Random variation of `delay` ${where}. netem may then reorder frames.";
    };
    loss = mkOption {
      type = percent;
      default = null;
      example = "1%";
      description = "Frames to drop at random ${where}.";
    };
    rate = mkOption {
      type = speed;
      default = null;
      example = "20mbit";
      description = ''
        The cable's speed ${where}. A frame is as large as the MTU, and
        `vivarium.mtu` is large: one 65000-byte frame takes 0.52 s at
        1mbit. Set the MTU of a slow link to 1500.
      '';
    };
  };

  direction =
    name:
    mkOption {
      type = types.submodule {
        options = conditions "on what the guest ${name}s, in place of the value for both directions";
      };
      default = { };
      example = {
        rate = "10mbit";
      };
      description = "The cable ${
        if name == "send" then "from" else "to"
      } the guest, where it differs from the value for both directions.";
    };
in
types.submodule {
  options = conditions "in each direction" // {
    send = direction "send";
    receive = direction "receive";
    buffer = mkOption {
      type = types.strMatching "${units.number}${units.time}";
      default = "100ms";
      example = "2s";
      description = ''
        How long a frame may wait for `rate`, as a real link's buffer
        (tbf's `latency`): past it, frames drop and TCP slows down. A long
        buffer is bufferbloat. Only with a `rate`.
      '';
    };
    limit = mkOption {
      type = types.ints.positive;
      default = 100000;
      description = ''
        The frames netem holds per direction while they wait out the
        delay. netem's own default, 1000, drops at a long delay, and that
        looks like loss: measured at 200ms, 480 drops and 248 Mbit/s
        against none and 1248 Mbit/s at 100000. The frames are in the
        shaping guest's memory, so it is a ceiling, not a cost.
      '';
    };
  };
}
