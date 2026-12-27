{
  # Where every dependency lives. nix/sources.nix says how it finds them:
  # the umbrella's lock, so huggorm builds the Nix pynix builds.
  sources ? import ./nix/sources.nix,
  # Another system's derivations build on a builder of it.
  system ? builtins.currentSystem,
  pkgs ? import sources.nixpkgs {
    inherit system;
    overlays = [ (import ./nix/shared/nix-master.nix sources.nix-master) ];
  },
  # The interpreter everything here builds for. The generator needs
  # 3.14, and a release nixpkgs can default to an older one.
  python3 ? pkgs.python3,
  # True for each pin in `byNixpkgs`: a pin holds no pins and no master
  # lane.
  pin ? false,
}:
let
  internal = rec {
    inherit pkgs;
    inherit (pkgs) lib;
    # huggorm-dsl, -decl and -gen for one interpreter's package set.
    pythonParts = python3: python3.pkgs.callPackage ./nix/python-parts.nix { };
    inherit (pythonParts python3) huggorm-dsl huggorm-decl huggorm-gen;

    # The interpreters of the free-threaded lanes.
    freeThreadedPythons = pkgs.callPackage ./nix/free-threaded.nix { inherit python3; };
    versions = import ./nix/versions.nix { inherit pkgs sources; };
    # A real venv for every interpreter here: no PYTHONPATH (nixidae/nixidae#1046).
    inherit ((import sources.nixvenv { inherit pkgs; }).lib) nixvenv;
    # nixvenv's pyproject.nix package sets, for `pythonSetWith` in each lane.
    nixvenvSets = (import sources.nixvenv { inherit pkgs sources; }).lib.ps;
    # The Nixes this nixpkgs gets lanes for: a release lane whose minor this
    # nixpkgs packages. A pin skips the master lane: a release holds an older
    # master than the minor the lane states.
    nixes = lib.filterAttrs (
      _: v: v.components or null != null && !(pin && v.master or false)
    ) versions;
    laneName = minor: "nix_${lib.replaceStrings [ "." ] [ "_" ] minor}";

    # `nixVersions.stable` and `nixVersions.latest`, each as the name of its
    # lane in `lanes`. A minor with a lane of its own names that lane. A minor
    # with none falls up: that Nix, under the patches of the next lane up,
    # the master lane last, as a lane named after the alias. It fails where
    # a patch or a test does, not on its version.
    aliases = lib.genAttrs [ "stable" "latest" ] (
      alias:
      let
        inherit (pkgs.nixVersions.${alias}) version;
        minor = lib.versions.majorMinor version;
        up = lib.sort (a: b: lib.versionOlder a.minor b.minor) (
          lib.filter (v: v.fork or null == null && lib.versionOlder minor v.minor) (lib.attrValues nixes)
        );
      in
      if nixes ? ${laneName minor} then
        {
          lane = laneName minor;
        }
      else if lib.versionOlder minor minors.base.minor then
        throw "huggorm: nixVersions.${alias} is ${version}, older than the oldest lane, ${minors.base.minor}"
      else if up == [ ] then
        throw "huggorm: nixVersions.${alias} is ${version}, and no lane is at or after ${minor}"
      else
        {
          lane = alias;
          fallen = {
            inherit minor;
            components = pkgs.nixVersions."nixComponents_${lib.replaceStrings [ "." ] [ "_" ] minor}";
            inherit (lib.head up) patches;
            wheels = (lib.head up).wheels or true;
          };
        }
    );
    # The fallen-up aliases, by alias name.
    fallen = lib.mapAttrs' (_: a: lib.nameValuePair a.lane a.fallen) (
      lib.filterAttrs (_: a: a ? fallen) aliases
    );

    # The lane the top-level `nix`, bindings and `huggorm` come from:
    # `nixVersions.latest`'s. Not the base, which is the oldest so the gates
    # hold.
    defaultLane = aliases.latest.lane;

    # The newest release lane with wheels. PyPA's image lacks the compiler a
    # newer Nix needs (`#embed`), so it can be older than the default lane.
    wheelLane = lib.last (
      lib.sort (a: b: lib.versionOlder nixes.${a}.minor nixes.${b}.minor) (
        lib.attrNames (
          lib.filterAttrs (_: v: v.fork or null == null && !(v.master or false) && v.wheels or true) nixes
        )
      )
    );

    # Each release Nix's `major.minor`, oldest first, from `nix/versions.nix`
    # and not from the pin, so every pin shares the declarations' gates. The
    # master lane states none: it moves, and a gate is a name in declare.py.
    #
    # The oldest is the BASE: the version a reader with no
    # `HUGGORM_NIX_VERSION` sees. Every later one is a GATE, a
    # `NIX_2_3x` name a declaration branches on. A gate means "this
    # version or later", so the base cannot be any but the oldest. Two
    # lanes can share a minor, and a gate is stated once.
    minors =
      let
        sorted = lib.sort (a: b: lib.versionOlder a.minor b.minor) (
          lib.mapAttrsToList (lane: v: {
            inherit lane;
            inherit (v) minor;
          }) (lib.filterAttrs (_: v: v ? components && !(v.master or false)) versions)
        );
      in
      {
        inherit sorted;
        base = lib.head sorted;
        newest = (lib.last sorted).minor;
        gates = lib.sort lib.versionOlder (
          lib.remove (lib.head sorted).minor (lib.unique (map (v: v.minor) sorted ++ versions.masterGates))
        );
      };
    gateName = at: "NIX_${lib.replaceStrings [ "." ] [ "_" ] at}";

    defaultMinor = (nixes // fallen).${defaultLane}.minor;

    # The gate lines `mypy.ini` may state for an editor: one release lane's
    # in `nix/versions.nix`. `check` passes the default lane's on the command
    # line, which replaces them, so a pin that moves `latest` leaves
    # `mypy.ini` true.
    mypyIniViews = map (
      minor:
      let
        held = lib.filter (at: lib.versionAtLeast minor at) minors.gates;
        notHeld = lib.filter (at: !(lib.versionAtLeast minor at)) minors.gates;
      in
      {
        inherit minor;
        lines =
          lib.optional (held != [ ]) "always_true = ${lib.concatMapStringsSep ", " gateName held}"
          ++ [ "always_false = ${lib.concatMapStrings (at: "${gateName at}, ") notHeld}DETERMINATE" ];
      }
    ) (lib.unique (map (v: v.minor) minors.sorted));

    # What a type checker holds constant for the Nix `minor`. It never
    # evaluates a comparison, only a name it is told about.
    checkerFlags =
      minor: fork:
      lib.concatMapStringsSep " " (
        at: (if lib.versionAtLeast minor at then "--always-true " else "--always-false ") + gateName at
      ) minors.gates
      + (if fork == "determinate" then " --always-true" else " --always-false")
      + " DETERMINATE";

    # The variants a lane can instrument its Nix and the bindings with.
    # `nix/sanitizer.nix` gives each one's rules.
    sanitizers = {
      tsan = pkgs.callPackage ./nix/sanitizer.nix { name = "thread"; };
      # TSAN on a free-threaded lane: `nix/sanitizer.nix` says what changes.
      tsanFreeThreaded = pkgs.callPackage ./nix/sanitizer.nix {
        name = "thread";
        freeThreaded = freeThreadedPythons;
      };
      ubsan = pkgs.callPackage ./nix/sanitizer.nix { name = "undefined"; };
      asan = pkgs.callPackage ./nix/sanitizer.nix { name = "address"; };
    };

    /**
      One Nix, patched, and everything huggorm builds against it, as a
      scope. `overrideScope` replaces a member for every member that takes
      it.

      # Inputs

      `components`
      : A nixpkgs Nix component scope, such as `pkgs.nixVersions.nixComponents_2_34`

      `patches`
      : The patches to append to every component

      `gc`
      : False builds libexpr with `-Dgc=disabled`. huggorm then makes no
        collector call, and the lane has no `boehmgc`.

      `sanitizer`
      : One of `sanitizers`, or null. It instruments every Nix component,
        the libraries `nix/sanitizer.nix` names, and the bindings.

      `wheels`
      : False when PyPA's manylinux image cannot build this Nix. A lane has
        `manylinux` wheels only with this, the collector and no sanitizer.

      `minor`
      : The `major.minor` the lane states in `nix/versions.nix`. The master
        lane reads it from master's `.version`.

      `master`
      : True for the lane that follows Nix master. `nixes` reads it, and its
        minor may be any at or after the newest release lane's.

      `upstreamVersion`
      : The NixOS/nix release `components` is. A fork states its base here,
        because its components carry the fork's own version.

      `fork`
      : The name of the fork `components` is, or null. Declarations read it
        as `DETERMINATE`.

      `boehmgc`, `boehmgcPatches`
      : The collector libexpr and the bindings link, and huggorm's patches
        for it. A fork that pins its own collector states both.

      `boost`
      : The boost `components` link. A sanitizer lane rebuilds this one, so
        a scope with its own boost (master, a fork) states it.

      `freeThreaded`
      : Builds on `freeThreadedPythons.python`. A TSAN lane then needs
        `sanitizers.tsanFreeThreaded`, whose suite runs on the instrumented
        interpreter.
    */
    mkLane =
      {
        components,
        patches,
        minor,
        master ? false,
        upstreamVersion ? components.version,
        fork ? null,
        boehmgc ? pkgs.nixDependencies.boehmgc,
        boehmgcPatches ? versions.boehmgcPatches,
        boost ? pkgs.nixDependencies.boost,
        gc ? true,
        sanitizer ? null,
        wheels ? true,
        freeThreaded ? false,
      }:
      # `majorMinor`, because `2.36pre...` sorts BEFORE `2.36` in
      # `versionAtLeast` (nixidae/nixidae#592).
      assert lib.assertMsg
        (
          if master then
            lib.versionAtLeast minor minors.newest
          else
            lib.versions.majorMinor upstreamVersion == minor
        )
        ''
          ${
            if master then
              "Nix master is ${upstreamVersion}, older than the newest release lane, ${minors.newest}."
            else
              "nix/versions.nix states ${minor}, and this nixpkgs gives ${upstreamVersion}."
          }
        '';
      assert lib.assertMsg (!(sanitizer.requiresNoGC or false) || !gc) ''
        The ${sanitizer.name} sanitizer needs `gc = false`: libexpr's meson
        refuses the collector with it, after a rebuild of the whole closure.
      '';
      assert lib.assertMsg
        ((sanitizer.freeThreaded or false) == (freeThreaded && sanitizer.name or "" == "thread"))
        ''
          A free-threaded lane under TSAN takes `sanitizers.tsanFreeThreaded`,
          and only such a lane does: TSAN on 3.14t needs CPython built for it.
        '';
      let
        # One boost for every component that takes it: the ASAN boost
        # changes the layout of a type they share.
        ucontextBoost = lib.optionalAttrs (sanitizer.needsUcontextBoost or false) {
          boost = sanitizer.sanitizeBoost boost;
        };
      in
      lib.makeScope pkgs.newScope (
        self:
        {
          inherit
            gc
            sanitizer
            nixvenv
            freeThreaded
            ;
          python3 = if freeThreaded then freeThreadedPythons.python else python3;
          python3Packages = self.python3.pkgs;
          inherit (pythonParts self.python3) huggorm-dsl huggorm-decl huggorm-gen;
          # The interpreter the suite runs on, over `python3`'s packages.
          testPython = sanitizer.testPython or null;

          nixComponents =
            let
              patched = (components.appendPatches patches).overrideScope (
                _: prev:
                {
                  nix-expr = prev.nix-expr.override (
                    (if gc then { inherit (self) boehmgc; } else { enableGC = false; }) // ucontextBoost
                  );
                }
                // lib.optionalAttrs (sanitizer != null) {
                  nix-util = prev.nix-util.override ucontextBoost;
                  nix-store = prev.nix-store.override (
                    { sqlite = sanitizer.sanitizeSqlite pkgs.sqlite; } // ucontextBoost
                  );
                }
              );
            in
            if sanitizer == null then
              patched
            else
              patched.overrideAllMesonComponents sanitizer.mesonComponentOverrides;
          # What every declaration gate reads.
          version = upstreamVersion;
          checkerFlags = checkerFlags minor fork;
          # What every reader of the declarations is told about this Nix.
          nixEnv = {
            HUGGORM_NIX_VERSION = upstreamVersion;
          }
          // lib.optionalAttrs (fork != null) { HUGGORM_NIX_FORK = fork; };
          # The CLI. nixpkgs' `nix_2_34` is `nix-everything`, which also
          # builds the manual and runs Nix's functional tests.
          nix = self.nixComponents.nix-cli;
          # The collector libexpr links. The bindings link the same one,
          # because a process loads one `libgc.so.1`.
          boehmgc =
            let
              patched = boehmgc.overrideAttrs (old: {
                patches = (old.patches or [ ]) ++ boehmgcPatches;
              });
            in
            if !gc then
              null
            else if sanitizer == null then
              patched
            else
              sanitizer.sanitizeBoehmGC patched;

          # `get-env.sh` as the `nix` binary embeds it, which is the text
          # `nix develop` adds to the store. Nix's `generate-header` wraps
          # the file in a raw string that starts on the line after
          # `R"__NIX_STR(`, so the text gains a leading newline, and the
          # file alone hashes to another shell derivation.
          getEnvSh = pkgs.runCommand "get-env.sh" { } ''
            { echo; cat ${self.nixComponents.nix-store.src}/src/nix/get-env.sh; } > "$out"
          '';

          # The licence texts of every library the manylinux wheel
          # bundles, as `licenses/<name>/<files>`, from the pinned
          # sources the image builds. Both lanes that carry licensing
          # files read this one: the dev install and the wheel.
          licenses = pkgs.callPackage ./nix/licenses.nix { };

          # The emitted C++ for this Nix. `HUGGORM_NIX_VERSION` picks each
          # declaration's `NIX_VERSION` branch (nixidae/nixidae#592).
          bindings-src = bindings-src.overrideAttrs self.nixEnv;
          # The generator's own suite, for this Nix, with no compile.
          generator-tests =
            pkgs.runCommand "huggorm-gen-tests-${self.version}"
              (
                {
                  src = lib.fileset.toSource {
                    root = ./packages/huggorm-gen;
                    fileset = lib.fileset.unions [
                      ./packages/huggorm-gen/pyproject.toml
                      ./packages/huggorm-gen/tests
                    ];
                  };
                  nativeBuildInputs = [
                    pkgs.ruff
                    (nixvenv {
                      python = self.python3;
                      packages = ps: [
                        self.huggorm-gen
                        self.huggorm-decl
                        self.huggorm-dsl
                        ps.pytest
                      ];
                      executables = [ "pytest" ];
                    })
                  ];
                  # `test_versions.py` holds `declare.py` to these.
                  HUGGORM_NIX_BASE = minors.base.minor;
                  HUGGORM_NIX_GATES = toString minors.gates;
                  # `$src` is read-only, and the emitter's ruff writes a cache
                  # into the working directory.
                  PYTHONDONTWRITEBYTECODE = "1";
                  RUFF_NO_CACHE = "true";
                }
                // self.nixEnv
              )
              ''
                set -o pipefail
                cd "$src"
                pytest -p no:cacheprovider | tee "$out"
              '';
          huggorm-bindings =
            let
              plain = self.callPackage ./packages/huggorm-bindings {
                inherit (self.nixComponents)
                  nix-util
                  nix-store
                  nix-expr
                  nix-fetchers
                  nix-flake
                  nix-cmd
                  ;
              };
            in
            if sanitizer == null then
              plain
            else
              plain.overrideAttrs (
                old:
                {
                  env =
                    (old.env or { })
                    // {
                      NIX_CFLAGS_COMPILE = sanitizer.flags;
                      NIX_CFLAGS_LINK = sanitizer.linkFlag;
                    }
                    // sanitizer.buildEnv;
                  dontStrip = true;
                }
                // sanitizer.buildAttrs plain
              );
          # The same build under clang, with every warning an error. gcc's
          # -Wall misses what clang warns about (-Wbraced-scalar-init, 30
          # of them once), and clang is what a darwin lane and clangd
          # compile the emitted C++ with.
          huggorm-bindings-clang = self.huggorm-bindings.overrideAttrs (old: {
            name = "${old.name}-clang";
            nativeBuildInputs = old.nativeBuildInputs ++ [ pkgs.clang ];
            preBuild = (old.preBuild or "") + ''
              export CC=clang CXX=clang++ LDSHARED="clang++ -shared"
            '';
            env = (old.env or { }) // {
              NIX_CFLAGS_COMPILE = "-Werror";
            };
          });
          huggorm-generated = self.callPackage ./packages/huggorm-generated { };
          # The `fod` extra of huggorm reads Nix source with it.
          tree-sitter-nix = self.callPackage ./nix/tree-sitter-nix.nix {
            pythonPackages = self.python3.pkgs;
            # `path` and `tree-sitter` in a Python set are PyPI packages.
            nixpkgsPath = pkgs.path;
            treeSitterCli = pkgs.tree-sitter;
            treeSitterNixSrc = sources.tree-sitter-nix-numtide;
          };
          nix-tcp-store = self.callPackage ./packages/nix-tcp-store {
            inherit (self.nixComponents) nix-util nix-store;
          };
          nix-tcp-store-check = self.callPackage ./packages/nix-tcp-store/check.nix { };
          uds-local-fs-check = self.callPackage ./nix/uds-local-fs-check.nix { };
          huggorm = self.callPackage ./packages/huggorm { };

          /*
            A pyproject.nix package set for a consumer's own projects over
            this lane's huggorm. huggorm, its bindings and its stubs are
            nixidae's own nixpkgs packages, so the set lifts them as roots.

            Type: pythonSetWith :: AttrSet -> AttrSet
          */
          pythonSetWith =
            {
              # The consumer's pyproject.toml directories. The set reads
              # them for their third-party dependencies.
              projectRoots ? [ ],
              # The consumer's projects, as an overlay over the set.
              overlay ? (_final: _prev: { }),
              # More nixpkgs packages of the consumer's own, lifted as roots
              # and left out of the lookup by name.
              nixpkgsRoots ? [ ],
              # Names `overlay` provides that no project directory is named
              # after, also left out of the lookup by name.
              exclude ? [ ],
              # The interpreter whose packages the set resolves names in. A
              # scope over this one that overrides `python3Packages` passes
              # its own interpreter here: `python3Packages.python` is the
              # interpreter without the overrides.
              python ? self.python3,
            }:
            let
              roots = [
                self.huggorm-bindings
                self.huggorm
                self.huggorm-generated
              ]
              ++ nixpkgsRoots;
            in
            nixvenvSets.mkPythonSet {
              inherit python overlay;
              nixpkgsRoots =
                roots
                ++ nixvenvSets.nixpkgsRootsFor {
                  inherit python projectRoots;
                  exclude = map lib.getName roots ++ exclude;
                };
            };
          # nix build --file . checks.suite, or 'lanes."nix_2_34-tsan".suite'
          suite = self.callPackage ./packages/huggorm/suite.nix {
            # With the shared base it extends, at the same relative path.
            ruffConfig =
              lib.fileset.toSource {
                root = ./.;
                fileset = lib.fileset.unions [
                  ./ruff.toml
                  ./nix/shared
                ];
              }
              + "/ruff.toml";
          };
          # What the suite imports, in the venv of `suite` and in `ourPython`.
          suitePackages =
            ps:
            [
              self.huggorm
              self.huggorm-bindings
              self.huggorm-generated
              # Several tests hold an artifact against the model the generator
              # builds (`declared_model()`), so the suite imports it.
              self.huggorm-gen
              self.huggorm-decl
              self.huggorm-dsl
              ps.pytest
              ps.anyio
              # A hung test is the failure this suite is most exposed to - a
              # server that never came up, or a native crash that took a
              # thread with it.
              ps.pytest-timeout
            ]
            ++ self.huggorm.optional-dependencies.fod
            ++ self.huggorm.optional-dependencies.ssh;
          ourPython = nixvenv {
            python = self.python3;
            # `check` types the two `setup.py` files too.
            packages = ps: self.suitePackages ps ++ [ ps.types-setuptools ];
            executables = [
              "python3"
              "pytest"
            ];
          };
          # The emitted front door, into the working tree.
          #
          # `huggorm/__init__.py` is generated (nixidae/nixidae#601) and the tree keeps
          # none of it, so `packages/huggorm/huggorm/` is a NAMESPACE portion.
          # Python's finder - and zuban's - prefer a regular package found
          # LATER on the path, so without this the tree's `huggorm` is not the
          # one anything reads: the dev loop `nix run test` exists for is
          # gone, and `check` typechecks the store's copy while reporting the
          # tree's file names. Both were measured.
          #
          # It writes a gitignored file into the tree, which is what both
          # `setup.py` files already do with their own output.
          #
          # -P, or it copies the file onto itself. Without it the cwd goes
          # first on sys.path, so once the copy exists `import huggorm` finds
          # THAT one and source and destination are one file.
          #
          # Run from the repository root.
          frontDoor = ''
            ${self.ourPython}/bin/python3 -P -c 'import huggorm, huggorm.aio, shutil; shutil.copyfile(huggorm.__file__, "packages/huggorm/huggorm/__init__.py"); shutil.copyfile(huggorm.aio.__file__, "packages/huggorm/huggorm/aio.py")'
          '';
          # nix run --file . internal.test -- [pytest args]
          # nix run --file . 'lanes."nix_2_34-tsan".test' -- [pytest args]
          #
          # The WHOLE suite, outside the sandbox. A build has no daemon, no db
          # and no writable store, so anything that touches a real store cannot
          # be a build check - and that half will only grow (nixidae/nixidae#574).
          # `suite` runs `pytest -m "not live"`; this runs everything.
          #
          # A sanitizer lane runs it under that sanitizer's `testEnv`.
          #
          # `python -m` puts the working directory first on sys.path, so the
          # tree's huggorm wins over the installed copy, and an edit is
          # testable without a rebuild. huggorm_bindings
          # and huggorm_generated still come from the store: one is compiled
          # and the other is generated, so neither exists in the tree.
          #
          # `frontDoor` first, or the tree's huggorm is a namespace portion
          # and the store's package wins the whole directory. See its comment.
          #
          # PYTEST_DEBUG_TEMPROOT gives this suite its OWN basedir, and that
          # is nixidae/nixidae#599. pytest's default is `$TMPDIR/pytest-of-$USER`,
          # keyed by USER and not by project, so every pytest on this machine
          # shares one directory. Three consequences, all measured:
          #
          #   - another project's leftovers are counted as this suite's, and
          #     were, twice;
          #   - its unremovable directories warn on every run here - 177 of
          #     them once, enough to push the totals line off the screen,
          #     which is how a broken build read as `0 FAILED`;
          #   - reclaiming means deleting everybody's.
          #
          # A FIXED path, not a per-run one. pytest keeps the three newest
          # numbered directories under the basedir and prunes the rest, so a
          # fresh root per run would defeat the pruning it relies on.
          #
          # The variable is named for debugging and is documented surface -
          # `pytest --help` lists it - and it only replaces the PARENT. The
          # `pytest-of-$USER` directory, the numbering, the locks and the
          # retention all still work exactly as they did.
          test = pkgs.writeShellApplication {
            name = "test";
            runtimeInputs = [
              pkgs.gitMinimal
              self.ourPython
            ];
            # `testEnv` first: `frontDoor` imports the bindings.
            text = lib.optionalString (sanitizer != null) sanitizer.testEnv + ''
              cd "''${HUGGORM_ROOT:-.}"
              ${self.frontDoor}
              cd packages/huggorm
              # The oracle the devshell's live test runs: the CLI of the Nix the
              # bindings link, and a `bash` for its derivation's builder.
              export HUGGORM_ORACLE_NIX="${self.nix}/bin/nix"
              export HUGGORM_ORACLE_BASH="${pkgs.bash}"
              export HUGGORM_TCP_STORE_PLUGINS="${self.nix-tcp-store}/lib/nix/plugins"
              export HUGGORM_TEST_SSH="${pkgs.openssh}/bin/ssh"
              # What the build tells the suite in `packages/huggorm`'s `env`.
              ${lib.toShellVars self.nixEnv}
              export ${toString (lib.attrNames self.nixEnv)}
              export HUGGORM_NIX_GC="${if self.huggorm-bindings.hasCollector then "1" else "0"}"
              export PYTEST_DEBUG_TEMPROOT="''${PYTEST_DEBUG_TEMPROOT:-/tmp/huggorm}"
              mkdir -p "$PYTEST_DEBUG_TEMPROOT"
              # Nix's fetcher cache under the suite's own root, as the
              # sandbox's HOME puts it: a git input the suite fetches
              # writes there, and every Nix process of the user's reads
              # the user's own cache.
              export XDG_CACHE_HOME="$PYTEST_DEBUG_TEMPROOT/cache"
              # A server keeps file contents under the state directory,
              # and one the user runs reads it too.
              export XDG_STATE_HOME="$PYTEST_DEBUG_TEMPROOT/state"
              # SAID OUT LOUD, because no gate can hold this. The suite runs
              # inside a build sandbox too, where the variable is unset and
              # the default root is right - so a test asserting the root
              # would have to skip there, and a gate that skips when it
              # breaks is this repo's named failure mode. One line names the
              # root instead, and a run that lost it says so.
              echo "temp: $PYTEST_DEBUG_TEMPROOT/pytest-of-$(id -un)"
              exec ${lib.optionalString (sanitizer != null) sanitizer.testPrefix}python3 -m pytest "$@"
            '';
          };
        }
        # nix build --file . lanes.nix_2_35.manylinux.checks
        // lib.optionalAttrs (wheels && gc && sanitizer == null) {
          manylinux = self.callPackage ./nix/manylinux {
            vivarium = (import sources.vivarium { inherit pkgs sources; }).lib;
          };
        }
      );

    # What each lane adds to its Nix, by the suffix of the lane's name.
    # ASAN needs `gc = false`, so `-asan` is also a lane with no collector.
    variants = {
      "" = { };
      nogc.gc = false;
      tsan.sanitizer = sanitizers.tsan;
      ubsan.sanitizer = sanitizers.ubsan;
      asan = {
        sanitizer = sanitizers.asan;
        gc = false;
      };
    };

    # Each Nix in `nixes` with each of `variants`, as `<version>-<suffix>`.
    lanesFor =
      variants: nixes:
      lib.concatMapAttrs (
        version: attrs:
        lib.mapAttrs' (
          suffix: extra:
          lib.nameValuePair (if suffix == "" then version else "${version}-${suffix}") (
            mkLane (attrs // extra)
          )
        ) variants
      ) nixes;

    # Every lane, by the name pynix's CI uses: each Nix in
    # `nix/versions.nix` with each variant, and each fallen-up alias.
    lanes = lanesFor variants (nixes // fallen);

    # Free-threaded lanes, for the default Nix as `latest` and for
    # Determinate Nix, so CI names them on any pin. The
    # Python side does not change with the Nix; Determinate's evaluator
    # threads call Python primops (`builtins.parallel`), which a GIL runs one
    # at a time and 3.14t runs at once.
    #
    # Not in `lanes`: pynix builds a scope over each of those with its own
    # GIL interpreter, so a free-threaded lane there would rebuild the
    # bindings with the GIL and keep only the name.
    freeThreadedLanes =
      lanesFor
        {
          ft.freeThreaded = true;
          ft-tsan = {
            freeThreaded = true;
            sanitizer = sanitizers.tsanFreeThreaded;
          };
        }
        (
          {
            latest = (nixes // fallen).${defaultLane};
          }
          // lib.filterAttrs (version: _: version == "determinate") nixes
        );
    inherit (lanes.${defaultLane})
      nix
      boehmgc
      huggorm-bindings
      huggorm-bindings-clang
      huggorm
      huggorm-generated
      nix-tcp-store
      nix-tcp-store-check
      uds-local-fs-check
      ourPython
      frontDoor
      suite
      test
      ;
    inherit (lanes.${wheelLane}) manylinux;

    # nix build --file . checks.every-nix-src
    #
    # The emitted C++ for every Nix version, about 4 s each with no
    # compile. Each version picks its own declaration branches, so a
    # refusal that only one version reaches fails here (nixidae/nixidae#698 sat
    # on main because nothing built the 2.35 one).
    every-nix-src = pkgs.linkFarm "huggorm-every-nix-src" (
      lib.mapAttrsToList (name: _: {
        inherit name;
        path = lanes.${name}.bindings-src;
      }) nixes
    );

    # nix build --file . checks.master-next-minor
    #
    # The master lane has no version ceiling: a minor that no declaration
    # names holds every gate true. So the git lane's emitted C++, emitted
    # as if master were one minor on, is the same text, and a master
    # release fails only where a patch or a test does.
    master-next-minor =
      let
        lane = lanes.git;
        parts = lib.splitVersion lane.version;
        next = "${lib.head parts}.${toString (lib.toInt (lib.elemAt parts 1) + 1)}.0";
        ahead = lane.bindings-src.overrideAttrs { HUGGORM_NIX_VERSION = next; };
      in
      pkgs.runCommand "huggorm-master-next-minor" { } ''
        diff --recursive ${lane.bindings-src} ${ahead}
        echo "${lane.version} and ${next} emit the same C++" > $out
      '';

    # nix build --file . checks.every-suite
    #
    # Every lane's suite: the set CI's test workflow builds, one job per lane.
    every-suite = pkgs.linkFarm "huggorm-every-suite" (
      lib.mapAttrsToList (name: lane: {
        inherit name;
        path = lane.suite;
      }) lanes
    );

    # nix build --file . checks.generator-tests
    #
    # The generator's suite for every Nix version, with no compile.
    generator-tests = pkgs.linkFarm "huggorm-generator-tests" (
      lib.mapAttrsToList (name: _: {
        inherit name;
        path = lanes.${name}.generator-tests;
      }) nixes
    );

    # nix build --file . internal.byNixpkgs.release.lanes.nix_2_35.huggorm
    #
    # This file again, on another nixpkgs, with that nixpkgs' Python 3.14.
    # `release` follows the latest NixOS release (nixidae/nixidae#659).
    byNixpkgs = lib.optionalAttrs (!pin) {
      release =
        let
          release = import sources.nixpkgs-release { inherit (pkgs.stdenv.hostPlatform) system; };
        in
        import ./. {
          inherit sources;
          pkgs = release;
          python3 = release.python314;
          pin = true;
        };
    };

    # nix build --file . checks.every-pin
    #
    # Each pin's emitted C++ and generator suite, with no compile.
    every-pin = pkgs.linkFarm "huggorm-every-pin" (
      lib.concatLists (
        lib.mapAttrsToList (name: p: [
          {
            name = "${name}-src";
            path = p.internal.every-nix-src;
          }
          {
            name = "${name}-generator-tests";
            path = p.internal.generator-tests;
          }
        ]) byNixpkgs
      )
    );

    # nix run --file . internal.python -- $args
    # to be able to run Python commands
    python = python3;

    # nix run --file . internal.remote-eval.driver -- --out DIR
    remote-eval = pkgs.callPackage ./nix/remote-eval {
      vivarium = (import sources.vivarium { inherit pkgs sources; }).lib;
      inherit
        nixvenv
        python3
        huggorm
        huggorm-bindings
        huggorm-generated
        ;
    };
    # The same test over a slow or long link, one attribute per condition:
    # nix run --file . internal.remote-eval-links.home.driver -- --out DIR --only git
    remote-eval-links = lib.mapAttrs (
      linkName: clientLink: remote-eval.override { inherit linkName clientLink; }
    ) (import ./nix/remote-eval/links.nix);
    # The `home` link on Determinate Nix, whose evaluator forces a value
    # on `eval-cores` threads: several reads can wait on the link at once.
    remote-eval-determinate = remote-eval.override {
      inherit (lanes.determinate)
        nixvenv
        python3
        huggorm
        huggorm-bindings
        huggorm-generated
        ;
      linkName = "home-determinate";
      clientLink = (import ./nix/remote-eval/links.nix).home;
    };
    # nix run --file . internal.check
    #
    # The same two tools the builds gate on, over the whole tree at once,
    # without a rebuild. zuban needs an interpreter rather than a search
    # path: a PEP 561 <pkg>-stubs package is found only through one, and
    # without it every binding type reads as Any and the check passes
    # while proving nothing (nixidae/nixidae#564).
    #
    # The venv's own interpreter, as suite.nix uses: zuban reads the
    # `pyvenv.cfg` beside the path it is given and never runs it, and
    # `${ourPython}/bin/python3` is a wrapper with none beside it. With
    # that path no third-party module was found (nixidae/nixidae#1059).
    check = pkgs.writeShellApplication {
      name = "check";
      runtimeInputs = [
        pkgs.ruff
        pkgs.zuban
        ourPython
      ];
      text = ''
        cd "''${1:-.}"
        ${frontDoor}
        echo "--- lint ---"
        ruff check --no-cache packages docs/getting-started docs/evaluate docs/check_architecture.py
        ruff format --no-cache --check packages docs/getting-started docs/evaluate docs/check_architecture.py
        echo "--- docs/architecture.md names only what exists ---"
        python3 docs/check_architecture.py
        # `mypy.ini` names every tree, so an editor and this read one
        # configuration. The two setup scripts are both module `setup`,
        # and the emitted package lives in the store, so each is its
        # own run under the same configuration.
        echo "--- typecheck: every tree mypy.ini names ---"
        zuban mypy --python-executable "${ourPython}/lib/venv/bin/python3" \
          ${checkerFlags defaultMinor null}
        # An editor reads `mypy.ini`, so it names one release lane's gates.
        if ! { ${
          lib.concatMapStringsSep " || " (
            view:
            "{ ${
              lib.concatMapStringsSep " && " (
                line: "grep --quiet --line-regexp --fixed-strings ${lib.escapeShellArg line} mypy.ini"
              ) view.lines
            }; }"
          ) mypyIniViews
        }; }; then
          echo "mypy.ini: always_true and always_false must state one release lane's gates:" >&2
          ${lib.concatMapStrings (
            view: "echo ${lib.escapeShellArg "  ${view.minor}: ${lib.concatStringsSep "; " view.lines}"} >&2\n"
          ) mypyIniViews}
          exit 1
        fi
        # The declarations branch on the gates and the fork, so every
        # other Nix gets a run of its own. The suite and the generated
        # surface need no such run here: each version's own build
        # typechecks them (nixidae/nixidae#592).
        echo "--- typecheck: the declarations, for each other Nix ---"
        ${lib.concatMapStrings
          (flags: ''
            zuban mypy --python-executable "${ourPython}/lib/venv/bin/python3" \
              ${flags} \
              packages/huggorm-dsl/src/huggorm_dsl packages/huggorm-decl/src/huggorm_decl
          '')
          (
            lib.remove (checkerFlags defaultMinor null) (
              lib.unique (lib.mapAttrsToList (_: v: checkerFlags v.minor (v.fork or null)) nixes)
            )
          )
        }
        echo "--- typecheck: the setup scripts ---"
        zuban mypy --python-executable "${ourPython}/lib/venv/bin/python3" packages/huggorm-bindings/setup.py
        zuban mypy --python-executable "${ourPython}/lib/venv/bin/python3" packages/huggorm-generated/setup.py
        zuban mypy --python-executable "${ourPython}/lib/venv/bin/python3" \
          packages/huggorm-bindings/_backend/huggorm_bindings_backend.py
        zuban mypy --python-executable "${ourPython}/lib/venv/bin/python3" docs/check_architecture.py
        echo "--- typecheck: the emitted package ---"
        zuban mypy --python-executable "${ourPython}/lib/venv/bin/python3" \
          "${huggorm-generated}/lib/python3.14/site-packages/huggorm_generated"
        # Built before this script runs, so a clang warning fails `check`.
        echo "--- clang -Werror: ${huggorm-bindings-clang} ---"
        echo "--- tcp:// over loopback: ${nix-tcp-store-check} ---"
        echo "--- unix://?local-fs=false: ${uds-local-fs-check} ---"
        echo "--- emitted C++ for every Nix: ${every-nix-src} ---"
        echo "--- emitted C++ and the generator's suite for every nixpkgs pin: ${every-pin} ---"
        echo "--- the generator's suite for every Nix: ${generator-tests} ---"
        echo "all checks passed"
      '';
    };

    # nix run --file . internal.show -- [files|surface]
    #
    # Read what the build produced, without knowing where the store put
    # it: the package sits at a store path nobody types. `surface` prints
    # the generated modules and `_policy.py`, the tables the wire reads.
    show = pkgs.writeShellApplication {
      name = "show";
      runtimeInputs = [
        ourPython
      ];
      text = ''
        pkg="${huggorm-generated}/lib/python3.14/site-packages"
        gen="$pkg/huggorm_generated"
        case "''${1:-files}" in
          files)
            echo "generated package: $gen"
            ls -1 "$gen"
            echo
            echo "binding stubs: $pkg/huggorm_bindings-stubs"
            ls -1 "$pkg/huggorm_bindings-stubs"
            ;;
          surface)
            for f in "$gen"/async_*.py "$gen"/protocols.py "$gen"/_classes.py \
                     "$gen"/free_functions.py "$gen"/_policy.py; do
              echo "=== $f ==="
              cat "$f"
            done
            ;;
          *)
            echo "usage: show [files|surface]" >&2
            exit 2
            ;;
        esac
      '';
    };

    # nix build --file . internal.bindings-src
    #
    # The emitted C++, on its own, for reading.
    #
    # There is no other way to see it. The bindings leaf writes its
    # sources at setup.py import and compiles them in the same build, so
    # nothing in the tree and nothing installed holds a `.cpp`. A
    # reviewer of a codegen change wants exactly that file.
    #
    # It runs the same emitter the leaf runs, with the same argument, so
    # this cannot show something the build did not produce.
    bindings-src =
      pkgs.runCommand "huggorm-bindings-src"
        {
          nativeBuildInputs = [
            (nixvenv {
              python = python3;
              packages = _: [
                huggorm-gen
                huggorm-decl
                huggorm-dsl
              ];
              executables = [ "python3" ];
            })
          ];
        }
        ''
          mkdir -p "$out"
          python3 -m huggorm_gen.cppgen.generate "$out"
        '';

    ghalib = (import sources.ghanix { inherit lib; }).lib;

    ciTestWorkflows.tests = import ./ci/workflows/tests.nix { inherit lib ghalib; };

    # What `tests` runs, by job: the workflow evaluates this when it runs.
    ciCases = ghalib.selectCases {
      suite = lib.attrNames lanes;
      free-threaded = lib.attrNames freeThreadedLanes;
      check = [ "check" ];
    };

    packages = {
      inherit
        huggorm
        huggorm-bindings
        huggorm-generated
        huggorm-dsl
        huggorm-decl
        huggorm-gen
        nix-tcp-store
        ;
      default = huggorm;
    };
    nixosModules = { };
    easykubenixModules = { };
    checks = {
      # `check` over a writable copy of the tree, so it builds in the
      # sandbox and its inputs (clang, every pin) build where builds go.
      lint-types = pkgs.runCommand "huggorm-lint-types" { } ''
        cp -r ${./.} tree
        chmod -R u+w tree
        export HOME=$TMPDIR
        ${lib.getExe check} tree
        touch $out
      '';
      inherit
        suite
        every-suite
        every-nix-src
        master-next-minor
        generator-tests
        every-pin
        huggorm-bindings-clang
        nix-tcp-store-check
        uds-local-fs-check
        ;
    };
    docs.default = pkgs.python3Packages.callPackage ./nix/docs.nix {
      inherit nixvenv;
      packages = [
        huggorm-bindings
        huggorm-generated
        huggorm
      ]
      # The API reference imports `huggorm.ssh`.
      ++ huggorm.optional-dependencies.ssh;
    };

    shell = pkgs.mkShell {
      packages = [
        ourPython
        pkgs.zuban
      ];
      shellHook = # bash
        ''
          export PYBIN="${ourPython}/bin/python3"
        '';
    };
  };
in
# The schema of nixidae/nixidae#1103, and `lanes`. `internal` is not public:
# its names may change without notice. Inside it, `lib` is nixpkgs' own.
{
  inherit (internal)
    packages
    nixosModules
    easykubenixModules
    checks
    docs
    shell
    ciTestWorkflows
    ciCases
    lanes
    freeThreadedLanes
    ;
  # pynix's Python set builds the tree-sitter-nix bindings from this
  # file, as huggorm's own set does.
  lib.tree-sitter-nix = ./nix/tree-sitter-nix.nix;
  # The name in `lanes` of the default lane, for a consumer that picks one.
  lib.defaultLane = internal.defaultLane;
  # The names in `lanes` of `nixVersions.stable` and `nixVersions.latest`.
  lib.aliases = internal.lib.mapAttrs (_: a: a.lane) internal.aliases;
  # The name in `lanes` of the newest release lane that builds wheels.
  lib.wheelLane = internal.wheelLane;
  inherit internal;
}
