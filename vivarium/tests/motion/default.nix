/*
  Does `vm.motion` turn a guest as a hand turns a phone, and can a test read
  and tap the screen of a guest whose picture turned with it?

  `phone` has an accelerometer. No desktop follows it here, so the test turns
  the kernel's console, which draws on the same panel as a desktop would.
  `still` has no accelerometer.

  `phone` also has a proximity sensor, so both sensors work in one guest.
*/
{ mkTest, ... }:
mkTest {
  name = "motion";
  nodes.phone = {
    vivarium.backend = "qemu";
    vivarium.sensors = {
      accelerometer = true;
      proximity = true;
    };
    vivarium.display = {
      enable = true;
      width = 768;
      height = 1024;
      touch = true;
    };
    services.getty.autologinUser = "root";
  };
  nodes.still = { };
  phases.motion = {
    script = ../phases/motion.py;
    after = [ "boot" ];
  };
}
