/*
  Does the caller own what a guest user writes to /artifacts, while the
  writer still owns it in the guest? nixidae/nixidae#1064.
*/
{ mkTest, ... }:
mkTest {
  name = "artifacts-owner";
  phases.test = {
    script = ../artifacts-owner.py;
    after = [ "boot" ];
  };
  nodes.one.users.users.tester.isNormalUser = true;
}
