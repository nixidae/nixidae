# A Poetry project, built as a graph of derivations.
#
# **This file makes no packaging decision**, as `./uv.nix` makes none. It reads
# `poetry.lock` with `builtins.fromTOML`, makes one `pkgs.fetchurl` for every
# file of every package, and gives that list to `./planner.nix`.
# `pydd.python._poetrylock` decides, inside the planner, which packages this
# target installs.
#
# **`poetry.lock` records no URL**, only a file name and a hash. PyPI serves a
# file at `/packages/<python tag>/<first letter>/<project>/<file>`, and an
# sdist under the tag `source`. So this reader takes packages of PyPI only.
{
  pkgs,
  pydd,
  /**
    The directory of the Poetry project. It holds `pyproject.toml` and
    `poetry.lock`, at lock version 2.1 or later.
  */
  project,
  /**
    The dependency groups to install. `null` takes the runtime dependencies, as
    `poetry install --only main` does.
  */
  groups ? null,
  /**
    The extras of the project to install.
  */
  extras ? [ ],
  /**
    The package of the lock that installs every wheel. pydd's own lock supplies it when the project's does not.
  */
  installer ? "installer",
  /**
    What an editable install of a local project points at.

    The default is a variable, so one environment serves every checkout, and
    your shell sets it to the checkout. A literal path makes an environment for
    that one tree.
  */
  editableRoot ? "$PYDD_EDITABLE_ROOT",
  /**
    How to install the project itself: `"editable"`, `"wheel"`, or `"sdist"`
    for a wheel built from its own source distribution.
  */
  mode ? "editable",
  /**
    Packages to build from their sdist, even when a wheel fits.
  */
  noBinary ? [ ],
  /**
    The name of the environment. `null` takes the name of the project.
  */
  venvName ? null,
  /**
    The interpreter that the environment runs.

    Keep the default on a machine that already holds `pkgs.python3`: another
    interpreter is a second one in the store.
  */
  python ? pkgs.python3,
  /**
    Values of PEP 508 marker keys that replace the computed ones, such as
    `{ platform_release = "6.12"; }`. A build does not know the kernel of the
    machine that runs the environment, so `platform_release` and
    `platform_version` are empty without this.
  */
  markers ? { },
  /**
    What a package needs to build from source, by package name, as
    `{ psutil = [ pkgs.stdenv.cc ]; }`. It replaces the hints of that package.
    A node runs no setup hook, so name each output that the build reads.
  */
  buildTools ? { },
  /**
    Whether a package built from source takes its native inputs from the same package in `python.pkgs`.
  */
  nixpkgsHints ? true,
  /**
    Packages to take from nixpkgs instead of the index, as
    `{ pyzmq = pkgs.python3Packages.pyzmq; }`. The lock still decides that the
    package is in the environment, and nothing compares the two versions.
  */
  fromNixpkgs ? { },
  /**
    Changes to the build of one package, as
    `{ numpy.env.NPY_DISABLE_SVML = "1"; }`. The keys are those of
    `[tool.pydd.overrides.<package>]`, in camelCase, and this argument wins per
    key.
  */
  overrides ? { },
  /**
    A function for each package that no other argument can build.

    It takes one artefact, `{ package, version, filename, kind, src }`, and
    returns a derivation that holds `lib/python<version>/site-packages`, such
    as one from `python.pkgs.buildPythonPackage`. `null` keeps pydd's own
    node.
  */
  builders ? { },
  /**
    Whether an evaluator in a planner may build to import. pydd's planners write derivations and build none.
  */
  allowImportFromDerivation ? false,
  /**
    Whether pydd's own lock supplies the installer and the common build
    backends that the project's lock does not hold. No lock file records a
    build backend.
  */
  buildSystems ? true,
}:
let
  inherit (pkgs) lib;

  pyproject = builtins.fromTOML (builtins.readFile (project + "/pyproject.toml"));
  lockFile = project + "/poetry.lock";
  document = builtins.fromTOML (builtins.readFile lockFile);

  poetryTable = pyproject.tool.poetry or { };
  projectName = pyproject.project.name or poetryTable.name;
  environmentName = if venvName != null then venvName else projectName;
  # `package-mode = false` is a project that only holds dependencies.
  packageMode = poetryTable."package-mode" or true;

  # The python tag of a wheel is the third field from the end of its name,
  # which holds whether or not the wheel carries a build tag.
  pythonTag =
    file:
    let
      fields = lib.splitString "-" (lib.removeSuffix ".whl" file);
    in
    builtins.elemAt fields (builtins.length fields - 3);

  isWheel = file: lib.hasSuffix ".whl" file;

  urlOf =
    name: file:
    "https://files.pythonhosted.org/packages/${
      if isWheel file then pythonTag file else "source"
    }/${builtins.substring 0 1 name}/${name}/${file}";

  artifactsOf =
    package:
    map (entry: {
      kind = if isWheel entry.file then "wheel" else "sdist";
      package = package.name;
      inherit (package) version;
      filename = entry.file;
      drv = pkgs.fetchurl {
        url = urlOf package.name entry.file;
        inherit (entry) hash;
        name = entry.file;
      };
    }) (package.files or [ ]);

  # A package that the lock file can build from source: it has an sdist, or it
  # is the project itself.
  sourceBuilt =
    map (package: package.name) (
      lib.filter (package: lib.any (entry: !(isWheel entry.file)) (package.files or [ ])) document.package
    )
    ++ lib.optional packageMode projectName;
  hintedBuildTools = lib.optionalAttrs nixpkgsHints (
    import ./hints.nix { inherit lib pkgs python; } sourceBuilt
  );

  overridden = import ./overrides.nix {
    inherit
      lib
      pkgs
      project
      projectName
      ;
    declared = pyproject.tool.pydd.overrides or { };
    inherit overrides;
  };

  ownArtifacts = lib.concatMap artifactsOf document.package;
  fallback = import ./build-systems {
    inherit pkgs;
    own = ownArtifacts;
  };

  planned = import ./planner.nix {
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
    buildTools = hintedBuildTools // overridden.buildTools // buildTools;
    overrides = overridden.nodes;
    inherit (overridden) dependencies;
    artifactOverrides = overridden.artifacts;
    artifacts = ownArtifacts ++ lib.optionals buildSystems fallback.rows;
    buildSystems = if buildSystems then fallback.lock else null;
    roots = [ ];
    venvName = environmentName;
    editables = lib.optionalAttrs packageMode {
      ${projectName} = {
        src = project;
        root = editableRoot;
        inherit mode;
      };
    };
    poetry = {
      lock = "${lockFile}";
      inherit groups extras;
    };
  };

  # An ordinary derivation, as `./uv.nix` gives it (nixidae/nixidae#788).
  root = import ../core/root.nix {
    inherit pkgs;
    name = environmentName;
    application = planned.out;
    passthru =
      builtins.removeAttrs planned [
        "out"
        # The root's own `overrideAttrs` is mkDerivation's, not the planner's.
        "overrideAttrs"
      ]
      // {
        dynamic = planned.out;
        env = root;
      };
  };
in
root
