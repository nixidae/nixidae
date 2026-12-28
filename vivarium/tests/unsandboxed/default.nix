/*
  What is `.unsandboxed`, and what may a caller's machine take from it?
  nixidae/nixidae#2360. See tests/checks/unsandboxed.py.

  No machine here offers `unsandboxed`, so the derivations are read and not
  built. The links are read from a sandboxed run: both checks have the same
  builder, `nix/verdict.py`.
*/
{
  pkgs,
  lib,
  mkTest,
  vivarium,
  checkScript,
  ...
}:
let
  run =
    more:
    mkTest (
      {
        name = "unsandboxed";
        nodes.one = { };
        phases.hello = {
          script = ../phases/hello.py;
          after = [ "boot" ];
        };
      }
      // more
    );
  test = run { };
  limited = run { timeout = 1800; };

  shape = drv: {
    inherit (drv) name;
    # Without its context: a dependency on the attempt would build it here.
    command = builtins.unsafeDiscardStringContext drv.buildCommand;
    noChroot = drv.__noChroot or false;
    features = drv.requiredSystemFeatures or [ ];
    local = drv.preferLocalBuild or false;
    fixed = drv ? outputHash || drv.__contentAddressed or false || drv.__impure or false;
  };
  both = check: {
    check = shape check;
    attempt = shape check.attempt;
  };
  evaluates = drv: (builtins.tryEval drv.drvPath).success;

  facts = {
    qemu = both test.qemu.unsandboxed;
    swapped = both test.unsandboxed.qemu;
    krun = both test.krun.unsandboxed;
    uml = both test.unsandboxed;
    limited = both limited.unsandboxed;
    sandboxed = both test.qemu;
    refused = lib.mapAttrs (_: drv: !evaluates drv) {
      container = test.container.unsandboxed;
      pytestCheck = vivarium.pytestCheck {
        name = "unsandboxed";
        src = ../verdict/red;
        runs.one = test.unsandboxed;
      };
    };
  };
in
pkgs.runCommand "vivarium-check-unsandboxed"
  {
    facts = builtins.toJSON facts;
    passAsFile = [ "facts" ];
  }
  ''
    ${pkgs.python3.interpreter} ${checkScript "unsandboxed.py"} "$factsPath" ${test} ${test.attempt}
    touch $out
  ''
