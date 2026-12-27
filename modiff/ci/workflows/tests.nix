# The test workflow, as a value. nixidae renders it to
# `.github/workflows/modiff-tests.yml`, with modiff as the working directory
# of every step. Tests run only in nixidae. nixidae/nixidae#4.
{
  name = "tests";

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
        name = "Build modiff";
        run = "nix build --file . packages.default --no-link --print-build-logs";
      }
      {
        name = "Run the checks";
        run = "nix build --file . --no-link --print-build-logs checks.pytest checks.lint checks.format checks.types";
      }
    ];
  };
}
