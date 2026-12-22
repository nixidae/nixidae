# A PEP 723 script, built as its environment and a program that runs it.
#
# A script declares its dependencies in a `# /// script` block, and
# `uv lock --script <script>` pins them in `<script>.lock`, a `uv.lock` with a
# `[manifest] requirements` table and no project. This file fetches each
# artefact of that lock and gives the list to `./planner.nix`;
# `pydd.python._script` walks the lock from the requirements, and refuses a
# lock whose requirements are not the block's.
#
# **The lock holds registry packages only.** A git or path source fails here,
# by name. The result is the environment, with the script as `bin/<name>`.
{
  pkgs,
  pydd,
  /**
    The path of the script.
  */
  script,
  /**
    The lock that `uv lock --script` writes beside the script.
  */
  lockFile ? script + ".lock",
  /**
    The name of the program and of the environment. The default is the file name without `.py`.
  */
  name ? pkgs.lib.removeSuffix ".py" (baseNameOf script),
  /**
    The package of the lock that installs every wheel. pydd's own lock supplies it when the project's does not.
  */
  installer ? "installer",
  /**
    Packages to build from their sdist, even when a wheel fits.
  */
  noBinary ? [ ],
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

  document = builtins.fromTOML (builtins.readFile lockFile);
  foreign = builtins.filter (package: !(package.source ? registry)) (document.package or [ ]);

  ownArtifacts = import ./registry-rows.nix { inherit pkgs document; };
  fallback = import ./build-systems {
    inherit pkgs;
    own = ownArtifacts;
  };

  sourceBuilt = map (package: package.name) (
    builtins.filter (package: package ? sdist) (document.package or [ ])
  );
  hintedBuildTools = lib.optionalAttrs nixpkgsHints (
    import ./hints.nix { inherit lib pkgs python; } sourceBuilt
  );
  overridden = import ./overrides.nix {
    inherit lib pkgs overrides;
    project = dirOf script;
    projectName = name;
    declared = { };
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
    venvName = name;
    script = {
      lock = "${lockFile}";
      source = "${script}";
    };
  };

  root = import ../core/root.nix {
    inherit pkgs name;
    application = planned.out;
    program = name;
    # The environment's own interpreter, which finds `pyvenv.cfg` beside it.
    # The script's own shebang is replaced, not kept below this one.
    postInstall = ''
      {
        echo "#!$application/bin/python"
        if [ "$(head -c 2 ${script})" = "#!" ]; then tail -n +2 ${script}; else cat ${script}; fi
      } > "$out/bin/${name}"
      chmod +x "$out/bin/${name}"
    '';
    passthru =
      builtins.removeAttrs planned [
        "out"
        "overrideAttrs"
      ]
      // {
        dynamic = planned.out;
        env = root;
      };
  };
in
lib.throwIf (foreign != [ ]) "script.nix: ${toString lockFile} resolves ${
  lib.concatMapStringsSep ", " (package: "'${package.name}'") foreign
} from a source that is not a registry, and this reader takes registry packages only" root
