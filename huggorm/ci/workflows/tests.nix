# The test workflow, as a value. nixidae renders it to
# `.github/workflows/huggorm-tests.yml`, with huggorm as the working
# directory of every step. nixidae/nixidae#4.
#
# One job per lane builds that lane's `suite`. Building the package does not
# run the suite (packages/huggorm/suite.nix says why), so this is the gate.
# `check` is the tree-wide lint, typecheck and clang -Werror gate: it broke
# unseen while nothing but a person ran it (nixidae/nixidae#1059).
#
# The lanes come from `ciCases` when the workflow runs: which Nix minors have
# a lane depends on the nixpkgs pin, and a rendered list goes stale when the
# pin moves (nixidae/nixidae#1871). A dispatch narrows the run with `select`.
{ lib, ghalib }:
let
  cases = ghalib.dynamicMatrix {
    cases = "ciCases";
    setup = [ ];
    ghanix = nix;
  };
  nix = {
    checkout.enable = true;
    freeDiskSpace.enable = false;
    nix.install.enable = true;
  };
  # `cache.yml` publishes the default lane alone, so these jobs push theirs.
  builds = lib.mkMerge [
    nix
    { nix.cachix.skipPush = false; }
  ];
  # One job per case of `group`, each building `<attr>."<lane>".suite`.
  perLane =
    group: attr:
    cases.forGroup group {
      runs-on = "ubuntu-24.04";
      timeout-minutes = 120;
      strategy = {
        fail-fast = false;
        matrix.lane = cases.matrix group;
      };
      env.LANE = "\${{ matrix.lane }}";
      ghanix = builds;
      steps = [
        {
          name = "Build the lane's suite";
          run = ''nix build --file . "${attr}.\"$LANE\".suite" --no-link --print-build-logs'';
        }
      ];
    };
in
{
  name = "tests";
  run-name = cases.runName;

  on = {
    pull_request = null;
    push = null;
    workflow_dispatch.inputs = cases.inputs;
  };

  jobs = cases.jobs // {
    suite = perLane "suite" "lanes";
    free-threaded = perLane "free-threaded" "freeThreadedLanes";
    check = cases.forGroup "check" {
      runs-on = "ubuntu-24.04";
      timeout-minutes = 120;
      ghanix = builds;
      steps = [
        {
          name = "Lint, typecheck, clang -Werror";
          run = "nix build --file . checks.lint-types --no-link --print-build-logs";
        }
      ];
    };
  };
}
