# A test workflow, as a value: `tests` builds `checks`, the gate, and
# `extended` builds `checksExtended`, the slow tests the gate leaves out.
# nixidae renders each to `.github/workflows/dinix-<name>.yml`, with dinix as
# the working directory of every step.
#
# One job that builds the attribute. One job and not one per test, because
# the guest system and the UML kernel are built here, and a second job would
# build them again rather than share them.
{ name, attr }:
{
  inherit name;

  on = {
    push = null;
    pull_request = null;
  };

  jobs.checks = {
    runs-on = "ubuntu-24.04";
    # A cold runner builds the UML kernel, the guest system and every service
    # closure before the first guest boots. GitHub's own ceiling is 6 hours.
    timeout-minutes = 350;
    ghanix = {
      checkout.enable = true;
      nix.install = {
        enable = true;
        # The container and rootless tests ask for it.
        uidRange = true;
        # A runner has four cores and a guest is a process, so running several
        # builds at once only makes each one slower.
        settings = {
          cores = 4;
          max-jobs = 1;
        };
      };
      # A UML guest boots inside the Nix sandbox, which unshares one.
      userNamespaces.enable = true;
    };
    steps = [
      # Evaluation answers in about a minute what a typo in a collection would
      # otherwise cost the whole build to find.
      {
        name = "Evaluate ${attr}";
        timeout-minutes = 20;
        run = "nix eval --raw --file .. dinix.${attr}.drvPath";
      }
      # --keep-going: one failing collection should not hide the state of the
      # others.
      {
        name = "Build ${attr}";
        timeout-minutes = 330;
        run = "nix build --file .. dinix.${attr} --no-link --print-build-logs --keep-going";
      }
    ];
  };
}
