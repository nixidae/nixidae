# Does the agent channel carry large answers, one after another, and large
# requests? nixidae/nixidae#1178: a QEMU guest stopped answering at the
# third answer. nixidae/nixidae#1573: a UML guest stopped answering after
# a request of 4000 bytes.
{ mkTest, ... }:
mkTest {
  name = "agent-output";
  backend = "qemu";
  nodes.one = { };
  phases.output = {
    script = ../agent-output.py;
    after = [ "boot" ];
    timeout = 300;
  };
  phases.input = {
    script = ../agent-input.py;
    after = [ "output" ];
    timeout = 300;
  };
}
