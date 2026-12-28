/*
  Does a run end at its `timeout`, with its evidence, whatever hangs?
  nixidae/nixidae#2360.

  - `awaits`: a phase that waits for ever at an `await`. The run stops as
    `ctl stop` stops it.
  - `blocks`: a phase that blocks the event loop, so nothing on the loop
    can stop it. The watchdog ends the process.
  - `pytest`: a sync test that never returns, in pytest's own thread. The
    watchdog again.
  - `ends`: a run that ends before its limit passes.

  Each boot is inside the limit, so it leaves room for a slow host.
  See tests/checks/run_limit.py.
*/
{
  pkgs,
  hostPkgs,
  mkTest,
  checkScript,
  ...
}:
let
  limit = 120;
  run =
    name: phase:
    mkTest {
      name = "limit-${name}";
      timeout = limit;
      nodes.one = { };
      phases.hang = {
        after = [ "boot" ];
      }
      // phase;
    };
  runs = {
    awaits = run "awaits" { script = ./awaits.py; };
    blocks = run "blocks" { script = ./blocks.py; };
    pytest = run "pytest" { pytest.tests = ./cases; };
    ends = run "ends" { script = ../phases/hello.py; };
  };
  # The check of a run past its limit fails, and names the limit as the cause.
  red = hostPkgs.testers.testBuildFailure' {
    drv = runs.awaits;
    expectedBuilderLogEntries = [ "the run timed out (exit 8)" ];
  };
in
pkgs.runCommand "vivarium-check-run-limit" { passthru = { inherit runs; }; } ''
  ${pkgs.python3.interpreter} ${checkScript "run_limit.py"} ${toString limit} \
    ${runs.awaits.attempt} ${runs.blocks.attempt} ${runs.pytest.attempt} ${runs.ends.attempt}
  test -e ${red}
  touch $out
''
