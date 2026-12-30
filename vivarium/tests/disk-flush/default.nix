/*
  Does a krun or UML guest wait for the host's disk only when it has to? Three
  guests: one as it comes, one that asks for the flushes, and one with a
  kept store, which must have them. `.uml` is the same on UML.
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
