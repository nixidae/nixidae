/*
  Do the fingers of `vm.touch` reach a guest's touchscreen as a person's do?

  `phone` has a touchscreen and no pointer; `desk` has both, so each must
  hear only its own events.
*/
{ mkTest, ... }:
let
  screen = {
    vivarium.backend = "qemu";
    vivarium.display = {
      enable = true;
      width = 1080;
      height = 2340;
      touch = true;
    };
    services.getty.autologinUser = "root";
  };
in
mkTest {
  name = "touch";
  nodes.phone = screen;
  nodes.desk = {
    imports = [ screen ];
    vivarium.display.pointer = true;
  };
  phases.touch = {
    script = ../phases/touch.py;
    after = [ "boot" ];
  };
}
