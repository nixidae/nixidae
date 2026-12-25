# The environment of one lock file, from what its reader found in it.
#
# `uv.nix`, `poetry.nix`, `pylock.nix` and `script.nix` each read one lock
# format. The rest is the same for all, and it is here: the hints of nixpkgs,
# the overrides, the build backends that the lock lacks, the planner and the
# root.
{
  # The arguments of the reader, which documents them. `uv.nix` adds what the
  # project declares to two of them, `noBinary` and `fromNixpkgs`.
  pkgs,
  pydd,
  installer,
  markers,
  noBinary,
  python,
  buildTools,
  nixpkgsHints,
  fromNixpkgs,
  overrides,
  builders,
  allowImportFromDerivation,
  buildSystems,

  # The name of the environment.
  name,
  # The rows of the menu that the lock itself holds.
  artifacts,
  # The packages that the lock can build from source. nixpkgs hints only these.
  sourceBuilt,
  # The directory that a path in `declared` starts from.
  project,
  # What a message about `declared` calls the project.
  projectName ? name,
  # `[tool.pydd.overrides]` of the project.
  declared ? { },
  # `[tool.pydd.build-tools]` of the project, as packages.
  declaredBuildTools ? { },
  # What else this format gives `./planner.nix`: its lock, and its trees.
  plan,
  # What else this format gives `../core/root.nix`.
  root ? { },
  # What else the result carries. `env` is the result itself, unless this names one.
  passthru ? { },
}:
let
  inherit (pkgs) lib;

  hintedBuildTools = lib.optionalAttrs nixpkgsHints (
    import ./hints.nix { inherit lib pkgs python; } sourceBuilt
  );

  overridden = import ./overrides.nix {
    inherit
      lib
      pkgs
      project
      projectName
      declared
      overrides
      ;
  };

  fallback = import ./build-systems {
    inherit pkgs;
    own = artifacts;
  };

  planned = import ./planner.nix (
    {
      inherit
        pkgs
        pydd
        installer
        markers
        noBinary
        python
        fromNixpkgs
        builders
        allowImportFromDerivation
        ;
      # The argument wins for the package that it names, and for no other one.
      buildTools = hintedBuildTools // declaredBuildTools // overridden.buildTools // buildTools;
      overrides = overridden.nodes;
      inherit (overridden) dependencies;
      artifactOverrides = overridden.artifacts;
      artifacts = artifacts ++ lib.optionals buildSystems fallback.rows;
      buildSystems = if buildSystems then fallback.lock else null;
      # The roots come out of the resolution, so this list adds nothing to them.
      roots = [ ];
      venvName = name;
    }
    // plan
  );

  # An ordinary derivation (nixidae/nixidae#788).
  environment = import ../core/root.nix (
    {
      inherit pkgs name;
      application = planned.out;
      passthru =
        builtins.removeAttrs planned [
          "out"
          # The root's own `overrideAttrs` is mkDerivation's, not the planner's.
          "overrideAttrs"
        ]
        // {
          dynamic = planned.out;
          env = environment;
        }
        // passthru;
    }
    // root
  );
in
environment
