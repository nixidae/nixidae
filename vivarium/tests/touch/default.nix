/*
  Do the fingers of `vm.touch` reach a guest's touchscreen as a person's do,
  and the movements of `vm.mouse` its mouse?

  `phone` has a touchscreen and no pointer. `desk` has both, and `pc` has a
  relative mouse beside its pointer, so each must hear only its own events.
*/
{ lib, mkTest, ... }:
let
  screen = {
    vivarium.backend = "qemu";
    vivarium.display = {
      enable = true;
      width = 1080;
      height = 2340;
      touch = lib.mkDefault true;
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
  nodes.pc = {
    imports = [ screen ];
    vivarium.display = {
      touch = false;
      mouse = true;
    };
  };
  phases.touch = {
    script = ../phases/touch.py;
    after = [ "boot" ];
  };
}
