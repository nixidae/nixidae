# Compute a matrix when the workflow runs

A matrix in a rendered workflow names its cases. It goes stale when the code
that defines the cases changes. `lib.dynamicMatrix` adds a first job, which
evaluates the cases from the checkout. Each other job reads its group from that
job.

Give the project an attribute that returns the cases. `lib.selectCases` lets a
person choose some of them when they start the workflow by hand:

```nix
# default.nix
{
  ciCases = ghalib.selectCases {
    nix = [ "2.34" "2.35" ];
    system = [ "x86_64-linux" ];
  };
}
```

Then use the cases in the workflow:

```nix
let
  cases = ghalib.dynamicMatrix {
    cases = "ciCases";
    setup = [
      (ghalib.steps.checkout { })
      (ghalib.steps.installNix { })
    ];
  };
in
ghalib.evalWorkflow {
  name = "Tests";
  run-name = cases.runName;
  on = {
    push = { };
    workflow_dispatch.inputs = cases.inputs;
  };
  jobs = cases.jobs // {
    nix = cases.forGroup "nix" {
      runs-on = "ubuntu-latest";
      strategy.matrix.version = cases.matrix "nix";
      steps = [ { run = "./test \${{ matrix.version }}"; } ];
    };
  };
}
```

`forGroup` skips the job when nobody selected a case of its group. GitHub fails
a job whose matrix is empty. Run a part of the matrix with
`gh workflow run tests.yml --field select=2.35`.

[Functions](functions.md) lists the arguments of both functions.
