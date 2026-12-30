/*
  Does a UML guest's flush reach the host's disk when it must? Two guests
  run under strace, which writes down the flushes the host gets: one that
  asks for them, and one with a kept store. Two more get the filter that
  answers the host's flushes, one per userspace, and their programs must
  not notice. Which guests get the filter is `disk-flush`.
  nixidae/nixidae#2471.
*/
{
  mkTest,
  hostPkgs,
  lib,
  ...
}:
let
  # The kernel under strace. The flushes land in the guest's own artifacts.
  traced =
    { config, ... }:
    {
      vivarium.boot.kernel.image = lib.getExe (
        hostPkgs.writers.writePython3Bin "linux-traced" { flakeIgnore = [ "E501" ]; } ''
          import os
          import sys

          artifacts = next(arg.split("=", 1)[1] for arg in sys.argv if arg.startswith("VIVARIUM_ARTIFACTS="))
          strace = "${lib.getExe hostPkgs.strace}"
          os.execv(strace, [
              strace, "--follow-forks", "--seccomp-bpf", "--decode-fds=path", "--signal=none",
              "--trace=fsync,fdatasync,sync,syncfs", f"--output={artifacts}/host-flushes",
              "${config.system.build.umlKernel}/linux", *sys.argv[1:],
          ])
        ''
      );
    };
in
mkTest {
  name = "uml-flush";
  backend = "uml";
  phases.test = {
    script = ../uml-flush.py;
    after = [ "boot" ];
  };
  nodes = {
    plain = { };
    measured = {
      imports = [ traced ];
      vivarium.diskFlush = true;
    };
    keeps = {
      imports = [ traced ];
      vivarium = {
        persist = [ "/var/lib/probe" ];
        persistSize = 256;
      };
    };
    ptraced.vivarium.seccomp = "off";
  };
}
