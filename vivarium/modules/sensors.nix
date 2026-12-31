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
  # A sensor through /dev/uhid. `vm.motion` (vivarium_runner/guest/motion.py) looks for the
  # file in /etc and writes the one that the file names.
  hid = name: driver: {
    assertions = [ (qemu name) ];
    boot.kernelModules = [
      "uhid"
      "hid-sensor-hub"
      driver
    ];
    hardware.sensor.iio.enable = lib.mkDefault true;
    # iio-sensor-proxy asks it before a client may read a sensor.
    security.polkit.enable = lib.mkDefault true;
    environment.etc."vivarium/${name}".text = "/run/vivarium/${name}\n";
    systemd.services."vivarium-${name}" = {
      description = "Sensor that vm.motion sets: ${name}";
      wantedBy = [ "multi-user.target" ];
      after = [ "systemd-modules-load.service" ];
      serviceConfig.ExecStart = "${
        pkgs.writers.writePython3 "vivarium-hid-sensor" { doCheck = false; } ./scripts/hid_sensor.py
      } ${name} /run/vivarium/${name}";
    };
  };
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

      It is a HID sensor, so the guest has an ordinary IIO device (`accel_3d` in
      `/sys/bus/iio/devices/iio:device*/name`), and `iio-sensor-proxy` tells
      desktops its orientation. To turn its picture is the desktop's work.
    '';
  };

  options.vivarium.sensors.proximity = lib.mkOption {
    type = lib.types.bool;
    default = false;
    description = ''
      Give the guest a proximity sensor, which `vm.motion` (`near`, `away`)
      sets: a phone that a test can hold against an ear. It starts with
      nothing near. QEMU backend only.

      It is a HID sensor, an IIO device called `prox`, and `iio-sensor-proxy`
      tells desktops (`ProximityNear`), within 0.7 s.
    '';
  };

  config = lib.mkMerge [
    (lib.mkIf cfg.accelerometer (hid "accelerometer" "hid-sensor-accel-3d"))
    (lib.mkIf cfg.proximity (hid "proximity" "hid-sensor-prox"))
    (lib.mkIf cfg.proximity {
      # iio-sensor-proxy takes no proximity sensor without a level: half of what `near` sets.
      services.udev.extraRules = ''
        SUBSYSTEM=="iio", ATTR{name}=="prox", ENV{PROXIMITY_NEAR_LEVEL}="50"
      '';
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
