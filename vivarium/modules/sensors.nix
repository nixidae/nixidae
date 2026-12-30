/*
  Sensors that a test sets: what a device measures of itself, not of a person.

  QEMU has none. The kernel makes one from a HID report descriptor written to
  /dev/uhid, and its own drivers take it from there, as on a real tablet.
*/
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.vivarium.sensors;
  # `vm.motion` (vivarium_runner/guest/motion.py) looks for the first and writes the second.
  marker = "vivarium/accelerometer";
  held = "/run/vivarium/accelerometer";
  qemu = option: {
    assertion = config.vivarium.backend == "qemu" && config.vivarium.kind == "nixos";
    message = ''
      vivarium.sensors.${option} needs `backend = "qemu"` and a NixOS guest: the
      kernel of a ${config.vivarium.backend} guest of kind ${config.vivarium.kind} lacks the drivers.
    '';
  };
in
{
  options.vivarium.sensors.battery = lib.mkOption {
    type = lib.types.bool;
    default = false;
    description = ''
      Give the guest a battery, a USB charger and a mains charger, which
      `vm.battery` (`level`, `plug`, `unplug`) sets. It starts at 80 percent, with
      nothing plugged in. QEMU backend only.

      The kernel's `test_power` makes them (`/sys/class/power_supply/test_*`), and
      UPower, on by default then, tells desktops.
    '';
  };

  options.vivarium.sensors.accelerometer = lib.mkOption {
    type = lib.types.bool;
    default = false;
    description = ''
      Give the guest an accelerometer, which `vm.motion` (`turn`,
      `accelerate`) moves: a phone that a test can turn on its side. QEMU
      backend only.

      It is a HID sensor, so the guest has an ordinary IIO device
      (`/sys/bus/iio/devices/iio:device0`), and `iio-sensor-proxy` tells
      desktops its orientation. To turn its picture is the desktop's work.
    '';
  };

  config = lib.mkMerge [
    (lib.mkIf cfg.accelerometer {
      assertions = [ (qemu "accelerometer") ];
      boot.kernelModules = [
        "uhid"
        "hid-sensor-hub"
        "hid-sensor-accel-3d"
      ];
      hardware.sensor.iio.enable = lib.mkDefault true;
      # iio-sensor-proxy asks it before a client may read a sensor.
      security.polkit.enable = lib.mkDefault true;
      environment.etc.${marker}.text = "${held}\n";
      systemd.services.vivarium-accelerometer = {
        description = "Accelerometer that vm.motion moves";
        wantedBy = [ "multi-user.target" ];
        after = [ "systemd-modules-load.service" ];
        serviceConfig.ExecStart = "${
          pkgs.writers.writePython3 "vivarium-accelerometer" { doCheck = false; } ./scripts/accelerometer.py
        } ${held}";
      };
    })
    (lib.mkIf cfg.battery {
      assertions = [ (qemu "battery") ];
      boot.kernelModules = [ "test_power" ];
      # Unset, the driver says that the mains is plugged in while the battery drains.
      boot.extraModprobeConfig = ''
        options test_power ac_online=off usb_online=off battery_status=discharging battery_capacity=80
      '';
      services.upower.enable = lib.mkDefault true;
    })
  ];
}
