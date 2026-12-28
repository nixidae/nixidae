# A test workflow. nixidae renders it to
# `.github/workflows/pynix-schedule.yml`, with pynix as the working
# directory of every step. nixidae/nixidae#4.
{
  repo ? import ../../. { },
}:
let
  workflow = import ./lib.nix { inherit repo; };
  inherit (workflow) cases;

  # **A dispatch tests the branch that it names, and a scheduled run tests
  # `main`.** `github.sha` is the commit of either when the run started. Not
  # `github.ref_name`: a `ci/` branch is gone when somebody runs it again.
  #
  # A dispatch needs the other half. `select` lets you run one job of this
  # workflow, and a checkout of `main` then builds code that the job under
  # test does not have.
  ref = "\${{ github.sha }}";
in
{
  name = "On schedule";
  run-name = cases.runName;
  on = {
    schedule = [ { cron = "17 3 * * *"; } ];
    workflow_dispatch.inputs = cases.inputs;
  };
  jobs =
    cases.jobs
    // workflow.mkMatrixTestJobs { inherit ref; }
    // {
      static-checks = cases.forGroup "static-checks" (workflow.mkStaticChecksJob { inherit ref; });
    };
}
