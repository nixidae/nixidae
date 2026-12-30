/*
  Does a guest wait for the host's disk only when it has to? Three guests:
  one as it comes, one that asks for the flushes, and one with a kept
  store, which must have them. On krun, and `.uml` and `.qemu` too.
  nixidae/nixidae#2469.
*/
{ mkTest, ... }:
mkTest {
  name = "disk-flush";
  backend = "krun";
  phases.test = {
    script = ../disk-flush.py;
    after = [ "boot" ];
  };
  nodes = {
    plain = { };
    measured.vivarium.diskFlush = true;
    keeps.vivarium = {
      persist = [ "/var/lib/probe" ];
      persistSize = 256;
    };
  };
}
