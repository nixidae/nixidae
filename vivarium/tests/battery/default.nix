/*
  Does a desktop see the battery that `vm.battery` sets?

  UPower stands for the desktop: every one of them asks it. `still` has no
  battery.
*/
{ mkTest, ... }:
mkTest {
  name = "battery";
  nodes.phone = {
    vivarium.backend = "qemu";
    vivarium.sensors.battery = true;
  };
  nodes.still = { };
  phases.battery = {
    script = ../phases/battery.py;
    after = [ "boot" ];
  };
}
