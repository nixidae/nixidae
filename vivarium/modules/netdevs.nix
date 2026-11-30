/*
  Every network device a guest has, by its name inside the guest: `vec0`
  and each of `vivarium.interfaces`, the router's ports among them. A
  module that acts on a device reads it here -- its NIC number, its MTU,
  its link, the unit that says it is there -- and never works out names
  or readiness itself.
*/
{
  config,
  lib,
  utils,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.vivarium;

  netdev = types.submodule (
    { name, ... }:
    {
      options = {
        name = mkOption {
          type = types.str;
          default = name;
          readOnly = true;
          description = "The device's name in the guest.";
        };
        nic = mkOption {
          type = types.ints.unsigned;
          description = ''
            The NIC number: 0 for `vec0`. Unique in the guest, so a name
            made from it, such as `ifb-n3`, fits in the kernel's 15
            characters whatever the device is called.
          '';
        };
        mtu = mkOption {
          type = types.ints.positive;
          description = "The device's MTU.";
        };
        link = mkOption {
          type = import ./link-type.nix lib;
          default = { };
          description = "What the guest's cable does on this device (modules/link.nix).";
        };
        ready = mkOption {
          type = types.nullOr types.str;
          description = ''
            The systemd unit the device comes and goes with: a unit that
            acts on it orders after this, binds to it and is wanted by it.
            Null for a device that is there before init starts.
          '';
        };
      };
    }
  );

  # udev names a NIC, by its MAC, so its device unit says when it is
  # there. A container has no udev: the launcher names its devices.
  nicReady =
    name:
    if cfg.backend == "container" then
      null
    else
      "sys-subsystem-net-devices-${utils.escapeSystemdPath name}.device";
in
{
  options.vivarium.netdevs = mkOption {
    type = types.attrsOf netdev;
    internal = true;
    description = "Every network device of the guest, by name.";
  };

  config.vivarium.netdevs = lib.mkMerge [
    (lib.listToAttrs (
      map (
        nic:
        lib.nameValuePair nic.name {
          inherit (nic) nic mtu;
          inherit (cfg.interfaces.${nic.name}) link;
          ready = lib.mkDefault (nicReady nic.name);
        }
      ) cfg.nics
    ))
    # The router has no uplink of its own.
    (lib.mkIf (!cfg.router.enable) {
      vec0 = {
        nic = 0;
        inherit (cfg) mtu;
        # Behind the router, the router's port shapes it.
        link = lib.mkIf (cfg.uplink.proxy != "router") cfg.uplink.link;
        ready = lib.mkDefault (nicReady "vec0");
      };
    })
  ];
}
