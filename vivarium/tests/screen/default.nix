/*
  Can a test read a guest's screen, type on it and point at it?

  `desk` has a screen with a getty on tty1; `blind` has none, the
  negative control. CI runs `screen.qemu`, where `blind` is QEMU too.
  `own` takes its own pictures (`vivarium.display.capture`), here of the
  console's framebuffer.
*/
{
  mkTest,
  lib,
  pkgs,
  ...
}:
mkTest {
  name = "screen";
  nodes.desk = {
    vivarium.backend = "qemu";
    vivarium.display = {
      enable = true;
      # Not QEMU's 100, so the size the guest reads can only be ours.
      ppi = 200;
    };
    services.getty.autologinUser = "root";
    environment.systemPackages = [ pkgs.libdrm.bin ]; # modetest
  };
  nodes.blind = { };
  nodes.own = {
    vivarium.backend = "qemu";
    vivarium.display = {
      enable = true;
      capture = [
        (lib.getExe (
          pkgs.writers.writePython3Bin "take-screen" { flakeIgnore = [ "E501" ]; } ''
            import os
            import sys

            if os.path.exists("/root/no-picture"):
                open(sys.argv[1], "wb").write(b"half")
                sys.exit("the compositor is not up")
            frame = open("/dev/fb0", "rb").read(1024 * 768 * 4)
            pixels = bytearray(1024 * 768 * 3)
            for channel in range(3):  # The framebuffer has blue first.
                pixels[channel::3] = frame[2 - channel::4]
            size = b"640 480" if os.path.exists("/root/wrong-size") else b"1024 768"
            open(sys.argv[1], "wb").write(b"P6\n" + size + b"\n255\n" + pixels)
          ''
        ))
      ];
    };
    services.getty.autologinUser = "root";
  };
  phases.screen = {
    script = ../phases/screen.py;
    after = [ "boot" ];
  };
}
