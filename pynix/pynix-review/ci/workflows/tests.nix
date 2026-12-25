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
    steps = [
      { uses = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"; } # v7.0.1
      {
        uses = "cachix/install-nix-action@6318fe6cd5deb648d66c8525c509e1bf68284989"; # master
        "with".extra_nix_config = ''
          access-tokens = github.com=''${{ github.token }}
          experimental-features = nix-command flakes
          trusted-users = root runner
          trusted-public-keys = cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY= nixidae.cachix.org-1:uCaVnitr9gF6HEQsBCFO7nAFaTpKMq9kiIFFvmh1tuA= lillecarl.cachix.org-1:NN/LLMg7mbyvZCu32Qlo8LpSHqNw7Rr3VBCEYQvRpT0=
          substituters = https://cache.nixos.org?priority=1 https://nixidae.cachix.org?priority=2 https://lillecarl.cachix.org?priority=3
        '';
      }
      {
        name = "Run the checks";
        run = "nix build --file . --no-link --print-build-logs --keep-going pynix-review.checks.pytest pynix-review.checks.lint pynix-review.checks.format pynix-review.checks.types";
      }
    ];
  };
}
