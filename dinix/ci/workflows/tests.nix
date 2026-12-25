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
    steps = [
      {
        uses = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"; # v7.0.1
        timeout-minutes = 10;
      }
      # The images and closures under test do not fit beside the runner's
      # preinstalled toolchains.
      {
        name = "Make room on the runner";
        timeout-minutes = 10;
        run = "sudo rm -rf /usr/lib/jvm /usr/share/dotnet /usr/share/swift /usr/local/.ghcup /usr/local/julia* /usr/local/lib/android /opt/az /usr/local/share/powershell /usr/local/share/chromium /opt/microsoft /opt/google /usr/lib/firefox && docker system prune --all --force && df -h /";
      }
      {
        uses = "cachix/install-nix-action@6318fe6cd5deb648d66c8525c509e1bf68284989"; # master
        timeout-minutes = 15;
        # A runner has four cores and a guest is a process, so running several
        # builds at once only makes each one slower.
        #
        # The container and rootless tests ask for `uid-range`, which Nix on
        # Linux lists among its own features but builds only with
        # `auto-allocate-uids`: "feature 'uid-range' requires the setting
        # 'auto-allocate-uids' to be enabled". ghanix's `uidRange` sets the same.
        "with".extra_nix_config = ''
          access-tokens = github.com=''${{ github.token }}
          experimental-features = nix-command flakes auto-allocate-uids cgroups
          trusted-users = root runner
          cores = 4
          max-jobs = 1
          auto-allocate-uids = true
          use-cgroups = true
          extra-system-features = uid-range
        '';
      }
      # A UML guest boots inside the Nix sandbox, which unshares a user
      # namespace, and Ubuntu's AppArmor denies an unprivileged one. The
      # unshare proves the sysctls took.
      {
        name = "Allow an unprivileged user namespace";
        timeout-minutes = 5;
        run = "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0; sudo sysctl -w kernel.unprivileged_userns_clone=1; unshare --user --map-root-user --mount --pid --fork --mount-proc true";
      }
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
