# pynix-review's test workflow, as a value. pynix names it `review-tests`, so
# nixidae renders it to `.github/workflows/pynix-review-tests.yml`, with pynix
# as the working directory of every step. Tests run only in nixidae.
# nixidae/nixidae#4.
{
  name = "pynix-review tests";

  on = {
    pull_request = null;
    push = null;
  };

  jobs.checks = {
    runs-on = "ubuntu-24.04";
    ghanix = {
      checkout.enable = true;
      # The closure is small.
      freeDiskSpace.enable = false;
      nix.install.enable = true;
    };
    steps = [
      {
        name = "Run the checks";
        run = "nix build --file . --no-link --print-build-logs --keep-going pynix-review.checks.pytest pynix-review.checks.lint pynix-review.checks.format pynix-review.checks.types";
      }
    ];
  };
}
