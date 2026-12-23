{ pkgs, pydd }:
let
  inherit (pkgs) lib;

  # One planner venv for every project of this pydd instance, and one more
  # with pyyaml for pnpm's lock. Nix does not memoise a call, so a venv made
  # in `npm` was made again for each project (nixidae/nixidae#1553).
  plannerVenvs = lib.genAttrs [ "npm" "pnpm" ] (
    reader:
    pydd.venv {
      modules = [
        ../../src/pydd/node/__init__.py
        ../../src/pydd/node/_npm.py
        ../../src/pydd/node/_readers.py
      ];
      pythonPath = lib.optional (reader == "pnpm") pkgs.python3Packages.pyyaml;
    }
  );

  npm =
    {
      /**
        The directory that holds `package.json` and the lock: a package, or the root of a workspace.
      */
      project,
      /**
        A directory that holds `project` and every file that the lock names outside it.
      */
      root ? project,
      /**
        The content of `package.json`.
      */
      manifest ? lib.importJSON (project + "/package.json"),
      /**
        The name of the result. The default is the package's name, and `scope-tool` for `@scope/tool`.
      */
      name ? lib.replaceStrings [ "@" "/" ] [ "" "-" ] (
        manifest.name
          or (throw "pydd.node.npm: ${toString project}/package.json names no package. Pass `name`.")
      ),
      /**
        The program that `nix run` starts. The default is the program with the name
        of the project, or its only program.
      */
      program ?
        let
          bins =
            if builtins.isString (manifest.bin or { }) then
              { ${name} = manifest.bin; }
            else
              manifest.bin or { };
        in
        if bins ? ${name} then
          name
        else if builtins.length (builtins.attrNames bins) == 1 then
          builtins.head (builtins.attrNames bins)
        else
          null,
      /**
        The Node that runs the scripts and the programs.
      */
      nodejs ? pkgs.nodejs,
      /**
        What the result leaves out, as npm's `--omit`. The build has every package.
      */
      omit ? [ "dev" ],
      /**
        The scripts of `package.json` that the build runs, in the project and in
        each workspace member that has them.
      */
      scripts ? [ "build" ],
      /**
        What the install script of a package builds with, by package name, as
        `{ canvas = [ pkgs.pkg-config pkgs.cairo.dev pkgs.cairo ]; }`. A node runs
        no setup hook, so name each output that the build reads.
      */
      buildTools ? { },
      /**
        Changes to one package, by package name. `env` sets variables of its
        install script, as `{ sharp.env.SHARP_FORCE_GLOBAL_LIBVIPS = "1"; }`.
        `src` is a tarball or a directory that replaces the package wherever the
        lock installs it.
      */
      overrides ? { },
      /**
        The hash of each git dependency, as `{ "isarray-2.0.5" = "sha256-..."; }`:
        the hash of the unpacked archive of the commit.
        `nix store prefetch-file --unpack <url>` prints it, and the planner's error
        names the URL.
      */
      outputHashes ? { },
      /**
        The lock to read. The default is the first that `project` holds of
        `package-lock.json`, `pnpm-lock.yaml`, `bun.lock` and `yarn.lock`.
      */
      lockfile ? lib.findFirst (file: builtins.pathExists (project + "/${file}")) null [
        "package-lock.json"
        "pnpm-lock.yaml"
        "bun.lock"
        "yarn.lock"
      ],
      /**
        The npm hashes of a Yarn 4 lock, which `pydd-yarn-integrity`
        (`packages.yarn-integrity`) writes. The default is `yarn-integrity.json`
        beside the lock, when it exists.
      */
      yarnIntegrity ?
        let
          file = project + "/yarn-integrity.json";
        in
        if builtins.pathExists file then file else null,
      /**
        More packages whose install scripts run, by name. pnpm and bun run only the
        scripts that the project allows, and the lock of Yarn v1 records no
        scripts.
      */
      installScripts ? [ ],
      /**
        The workspace members to install and build, by path, as
        `[ "apps/server" ]`: each one, every member that it links to, and the
        project. `null` takes all. `lib.out` refuses a list.
      */
      members ? null,
      /**
        The tool that is on `PATH` for the project's scripts, beside npm. The
        default is the tool of the lock: pnpm, bun or Yarn.
      */
      packageManager ?
        {
          "pnpm-lock.yaml" = pkgs.pnpm;
          "bun.lock" = pkgs.bun;
          # Yarn 2+ names itself in `packageManager`, as corepack reads it.
          "yarn.lock" =
            if lib.hasPrefix "yarn@1." (manifest.packageManager or "yarn@1.") then
              pkgs.yarn
            else
              pkgs.yarn-berry;
        }
        .${lockfile} or null,
      /**
        The environment of the project's `scripts`, as
        `{ VITE_API_URL = "/api"; }`. The install script of a package takes
        `overrides.<name>.env`.
      */
      scriptEnv ? { },
    }:
    assert lib.assertMsg (lockfile != null) (
      "pydd.node.npm: ${toString project} holds no package-lock.json, pnpm-lock.yaml, bun.lock "
      + "or yarn.lock. The planner builds what the lock pins. Run `npm install --package-lock-only` "
      + "there, and commit the file."
    );
    assert lib.assertMsg (members == null || pydd.protocol != "out") (
      "pydd.node.npm: `members` filters the lock in the planner, and in out mode the host "
      + "makes every node. Use a mode with a planner socket."
    );
    let
      # `"pydd"` of `package.json`:
      #
      #     "pydd": { "buildTools": { "canvas": ["pkg-config", "cairo.dev", "cairo"] } }
      #
      # A value names an attribute of `pkgs`, and a dot walks into it.
      declared = manifest.pydd or { };
      attributeOf =
        package: attribute:
        let
          parts = lib.splitString "." attribute;
        in
        if lib.hasAttrByPath parts pkgs then
          lib.getAttrFromPath parts pkgs
        else
          throw (
            "pydd.node.npm: \"pydd\".buildTools of ${name} gives '${package}' "
            + "the name '${attribute}', and nixpkgs holds no attribute of that name."
          );
      tools =
        lib.mapAttrs (package: map (attributeOf package)) (declared.buildTools or { }) // buildTools;
      env = lib.zipAttrsWith (_: lib.foldl' (a: b: a // b) { }) [
        (lib.mapAttrs (_: override: override.env or { }) (declared.overrides or { }))
        (lib.mapAttrs (_: override: override.env or { }) overrides)
      ];
      sources = lib.mapAttrs (_: override: override.src) (
        lib.filterAttrs (_: override: override ? src) overrides
      );
      native = lib.mapAttrs (
        package: _:
        {
          tools = map toString (tools.${package} or [ ]);
          env = env.${package} or { };
        }
        // lib.optionalAttrs (sources ? ${package}) { src = "${sources.${package}}"; }
      ) (tools // env // sources);

      source =
        if builtins.isPath root then
          lib.cleanSourceWith {
            src = root;
            filter = path: _: baseNameOf path != "node_modules";
            name = "${name}-source";
          }
        else
          root;
      subdir =
        if root == project then
          "."
        else if builtins.isPath root then
          lib.path.removePrefix root project
        else
          lib.removePrefix "/" (lib.removePrefix (toString root) (toString project));
      # What an install script runs with: stdenv's own tools, a C compiler,
      # and the Python that node-gyp runs on.
      scriptTools = pkgs.stdenv.initialPath ++ [
        pkgs.stdenv.cc
        pkgs.python3
      ];
      # Each package that a node reads, with the derivation that builds it. A
      # node names that derivation as its input, as a string in Nix would.
      built = [
        nodejs
        pkgs.python3
        pkgs.cacert
      ]
      ++ scriptTools
      ++ lib.concatLists (builtins.attrValues tools)
      ++ builtins.filter lib.isDerivation (builtins.attrValues sources)
      ++ lib.optional (packageManager != null) packageManager;
      refs = builtins.listToAttrs (
        map (drv: {
          name = builtins.unsafeDiscardStringContext "${drv}";
          value = [
            (builtins.unsafeDiscardOutputDependency drv.drvPath)
            (drv.outputName or "out")
          ];
        }) built
      );
      menu = {
        inherit
          name
          subdir
          omit
          scripts
          native
          refs
          ;
        project = "${source}";
        nodejs = "${nodejs}";
        python = "${pkgs.python3}";
        script = "${../../src/pydd/node/scripts/package.py}";
        cacert = "${pkgs.cacert}";
        tools = map toString scriptTools;
        libc = if pkgs.stdenv.hostPlatform.isMusl then "musl" else "glibc";
        hashes = outputHashes;
        inherit lockfile;
        install_scripts = declared.installScripts or [ ] ++ installScripts;
      }
      # Only when set, so the menu of every other project keeps its hash.
      // lib.optionalAttrs (members != null) { inherit members; }
      // lib.optionalAttrs (yarnIntegrity != null) { yarn_integrity = "${yarnIntegrity}"; }
      // lib.optionalAttrs (packageManager != null) { manager = "${packageManager}"; }
      // lib.optionalAttrs (scriptEnv != { }) { script_env = scriptEnv; };
      # On released Nix the host makes each node, and the planner writes only
      # the root (`./graph.nix`). Each node's `.drv` is an input of the
      # planner, and nothing builds it until the root names it.
      hostNodes =
        if lockfile != "package-lock.json" then
          throw (
            "pydd.node.npm: out mode reads npm's lock on the host, and ${toString project} has "
            + "${lockfile}. Use a mode with a planner socket, or write package-lock.json."
          )
        else
          import ./graph.nix {
            inherit lib menu;
            inherit (pkgs.stdenv.hostPlatform) system;
            lock = lib.importJSON (project + "/package-lock.json");
          };
      planned = pydd.mkPlanner {
        inherit name menu;
        plan = pkgs.writeText "plan.py" "import sys\nfrom pydd.node._npm import main\nsys.exit(main())\n";
        venv = plannerVenvs.${if lockfile == "pnpm-lock.yaml" then "pnpm" else "npm"};
        env = lib.optionalAttrs (pydd.protocol == "out") {
          PYDD_HOST_NODES = toString (
            map (node: builtins.unsafeDiscardOutputDependency node.drvPath) (builtins.attrValues hostNodes)
          );
        };
      };
    in
    import ../core/root.nix {
      inherit pkgs name program;
      application = planned.out;
      passthru =
        builtins.removeAttrs planned [
          "out"
          "overrideAttrs"
        ]
        // {
          dynamic = planned.out;
          # A development shell with node, npm and the tools of every package.
          shell = pkgs.mkShell {
            name = "${name}-shell";
            nativeBuildInputs = [ nodejs ];
            buildInputs = lib.unique (lib.concatLists (builtins.attrValues tools));
            env = lib.foldl' (a: b: a // b) { } (builtins.attrValues env);
          };
          # What the planner and the nodes run on, for copying to a store.
          closure = pkgs.linkFarmFromDrvs "${name}-closure" (
            [
              planned.closure
              nodejs
              pkgs.python3
              pkgs.cacert
            ]
            ++ scriptTools
          );
        };
    };
in
{
  /**
    An npm project, planned at build time from its `package-lock.json`: a
    fixed-output fetch and one node for each package.

    Takes `project`, the directory that holds `package.json` and
    `package-lock.json`. Returns an ordinary derivation that holds the
    project in `lib/node_modules/<the name in package.json>` (not the
    `name` argument, which names the store path) and its programs in `bin`, with
    `override` over these arguments. Its `passthru` holds `planner`,
    `dynamic` (the output that the planner submits), `shell` and `closure`.
  */
  npm = lib.makeOverridable npm;
}
