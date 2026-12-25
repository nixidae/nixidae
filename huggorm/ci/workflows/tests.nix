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
{ ghalib }:
let
  setup = [
    { uses = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"; } # v7.0.1
    {
      uses = "cachix/install-nix-action@6318fe6cd5deb648d66c8525c509e1bf68284989"; # master
      "with".extra_nix_config = ''
        access-tokens = github.com=''${{ github.token }}
        experimental-features = nix-command flakes
      '';
    }
  ];
  cachix = {
    uses = "cachix/cachix-action@db925c3132f7fabf33e4c53b1da69595cfb2405a"; # master
    "with" = {
      authToken = "\${{ secrets.CACHIX_AUTH_TOKEN }}";
      name = "nixidae";
      extraPullNames = "lillecarl";
      useDaemon = false;
    };
  };
  cases = ghalib.dynamicMatrix {
    cases = "ciCases";
    inherit setup;
  };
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
      steps = setup ++ [
        cachix
        {
          name = "Build the lane's suite";
          run = ''nix build --file . "${attr}.\"$LANE\".suite" --no-link --print-build-logs'';
        }
      ];
    };
in
ghalib.evalWorkflow {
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
      steps = setup ++ [
        cachix
        {
          name = "Lint, typecheck, clang -Werror";
          run = "nix build --file . checks.lint-types --no-link --print-build-logs";
        }
      ];
    };
  };
}
