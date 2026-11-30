/*
  A command the kernel kills for memory fails as a command, and the agent
  that ran it goes on answering. ../phases/agent-oom.py.
*/
{ mkTest, ... }:
mkTest {
  name = "agent-oom";
  nodes.a = { };
  phases.oom = {
    script = ../phases/agent-oom.py;
    after = [ "boot" ];
  };
}
