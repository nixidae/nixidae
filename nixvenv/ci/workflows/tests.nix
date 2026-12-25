# The test workflow, as a value. nixidae renders it to
# `.github/workflows/nixvenv-tests.yml`, with nixvenv as the working
# directory of every step. nixidae/nixidae#4.
{
  name = "tests";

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
        '';
      }
      # nixvenv takes `pkgs` and pins none, so the umbrella gives it one.
      {
        name = "Build checks";
        run = "nix build --file .. nixvenv.checks --no-link --print-build-logs";
      }
    ];
  };
}
