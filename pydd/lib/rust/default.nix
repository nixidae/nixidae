{ pkgs, pydd }:
let
  inherit (pkgs) lib;

  # One planner venv for every project of this pydd instance. Nix does not
  # memoise a call, so a venv made in `cargo` was made again for each
  # project and command (nixidae/nixidae#1553).
  plannerVenv = pydd.venv {
    modules = [
      ../../src/pydd/rust/__init__.py
      ../../src/pydd/rust/_cargo.py
    ];
  };

  cargo =
    {
      /**
        The directory that holds `Cargo.toml` and `Cargo.lock`: a package, or the root of a workspace.
      */
      project,
      /**
        A directory that holds `project` and every path dependency of it, when one lies outside `project`.
      */
      root ? project,
      /**
        The name of the result. The default is the name of the package. A virtual
        workspace has none, so it needs this argument.
      */
      name ?
        (lib.importTOML (project + "/Cargo.toml")).package.name or (throw (
          "pydd.rust.cargo: ${toString project}/Cargo.toml is a virtual workspace, "
          + "so it names no package. Pass `name`."
        )),
      /**
        The package set of the platform that the binaries run on, such as
        `pkgs.pkgsCross.aarch64-multiplatform`. The compiler and every build
        script run on its `buildPackages`; the hints, the libraries and the linker
        of the binaries come from it.
      */
      targetPkgs ? pkgs,
      /**
        The Rust compiler.
      */
      rustc ? targetPkgs.buildPackages.rustc,
      /**
        The cargo that plans the build.
      */
      cargo ? targetPkgs.buildPackages.cargo,
      /**
        The linker of the binaries.
      */
      cc ? targetPkgs.stdenv.cc,
      /**
        The linker of build scripts and proc-macros, which run where they build.
      */
      hostCc ? targetPkgs.buildPackages.stdenv.cc,
      /**
        The target triple that rustc gets.
      */
      target ? targetPkgs.stdenv.hostPlatform.rust.rustcTarget,
      /**
        The program that `nix run` starts. The default is the name of the package,
        and `null` for a virtual workspace.
      */
      program ? if (lib.importTOML (project + "/Cargo.toml")) ? package then name else null,
      /**
        The workspace members to build, as `cargo --package`. Without names, the default members.
      */
      packages ? [ ],
      /**
        The features to enable, as `cargo --features`.
      */
      features ? [ ],
      /**
        Cargo's `--no-default-features`.
      */
      noDefaultFeatures ? false,
      /**
        Cargo's `--all-features`.
      */
      allFeatures ? false,
      /**
        Cargo's `--profile`.
      */
      profile ? "release",
      /**
        The hash of each git dependency, as `{ "itoa-1.0.15" = "sha256-..."; }`.
      */
      outputHashes ? { },
      /**
        Fetch a git dependency at evaluation, with no hash.
      */
      allowBuiltinFetchGit ? false,
      /**
        Whether a crate takes its tools and variables from nixpkgs' `defaultCrateOverrides`.
      */
      nixpkgsHints ? true,
      /**
        What a crate builds with, by crate name, as
        `{ openssl-sys = [ pkgs.pkg-config pkgs.openssl.dev pkgs.openssl ]; }`.
        It replaces the hints of that crate, and reaches its build script and its
        compile: `bin` on `PATH`, `lib/pkgconfig` and `share/pkgconfig` on
        `PKG_CONFIG_PATH`, `lib` on `LIBRARY_PATH`, and `include` in `CFLAGS` and
        `CXXFLAGS`. A node runs no setup hook, so name each output that the build
        reads.
      */
      buildTools ? { },
      /**
        Environment variables of a crate, by crate name, as
        `{ zstd-sys.env.ZSTD_SYS_USE_PKG_CONFIG = "1"; }`. They add to the hints,
        and win per variable.
      */
      overrides ? { },
      /**
        Store paths to place in the source, by path relative to `root`, as
        `{ dist = "${frontend}/dist"; }` for a crate that embeds a web build. The
        lock and the manifests still come from `project`, so evaluation does not
        wait for these builds.
      */
      files ? { },
    }:
    assert lib.assertMsg (builtins.pathExists (project + "/Cargo.lock")) (
      "pydd.rust.cargo: ${toString project} holds no Cargo.lock. The planner builds what "
      + "the lock pins, offline. Run `cargo generate-lockfile` there, and commit the file."
    );
    assert lib.assertMsg (pydd.protocol != "out") (
      "pydd.rust.cargo: plannerProtocol = \"out\" needs the host to make every node, "
      + "and only cargo, in a build, knows the units. Use \"rpc\" or \"recursive\"."
    );
    let
      # `[package.metadata.pydd]` of the project, or `[workspace.metadata.pydd]`.
      #
      #     [package.metadata.pydd.build-tools]
      #     openssl-sys = ["pkg-config", "openssl.dev", "openssl"]
      #
      #     [package.metadata.pydd.overrides.zstd-sys]
      #     env = { ZSTD_SYS_USE_PKG_CONFIG = "1" }
      #
      # A value of `build-tools` names an attribute of `pkgs`, and a dot
      # walks into it.
      manifest = lib.importTOML (project + "/Cargo.toml");
      declared = (manifest.workspace.metadata.pydd or { }) // (manifest.package.metadata.pydd or { });
      attributeOf =
        crate: attribute:
        let
          parts = lib.splitString "." attribute;
        in
        if lib.hasAttrByPath parts targetPkgs then
          lib.getAttrFromPath parts targetPkgs
        else
          throw (
            "pydd.rust.cargo: [package.metadata.pydd.build-tools] of ${name} gives '${crate}' "
            + "the name '${attribute}', and nixpkgs holds no attribute of that name."
          );
      lock = lib.importTOML (project + "/Cargo.lock");
      hinted = lib.optionalAttrs nixpkgsHints (
        import ./hints.nix {
          inherit lib;
          pkgs = targetPkgs;
        } lock.package
      );
      tools =
        lib.mapAttrs (_: hint: hint.tools) hinted
        // lib.mapAttrs (crate: map (attributeOf crate)) (declared.build-tools or { })
        // buildTools;
      env = lib.zipAttrsWith (_: lib.foldl' (a: b: a // b) { }) [
        (lib.mapAttrs (_: hint: hint.env) hinted)
        (lib.mapAttrs (_: override: override.env or { }) (declared.overrides or { }))
        (lib.mapAttrs (_: override: override.env or { }) overrides)
      ];
      native = lib.mapAttrs (crate: _: {
        tools = map toString (tools.${crate} or [ ]);
        env = env.${crate} or { };
      }) (tools // env);

      # A store path, such as a fetch, is taken as it is.
      tree =
        if builtins.isPath root then
          lib.cleanSourceWith {
            src = root;
            filter = path: _: baseNameOf path != "target";
            name = "${name}-source";
          }
        else
          root;
      source =
        if files == { } then
          tree
        else
          pkgs.runCommand "${name}-source" { } (
            ''
              cp -r ${tree} $out
              chmod -R u+w $out
            ''
            + lib.concatStrings (
              lib.mapAttrsToList (path: file: ''
                mkdir -p "$out/${dirOf path}"
                rm -rf "$out/${path}"
                cp -r ${file} "$out/${path}"
              '') files
            )
          );
      subdir =
        if root == project then
          "."
        else if builtins.isPath root then
          lib.path.removePrefix root project
        else
          lib.removePrefix "/" (lib.removePrefix (toString root) (toString project));
      # nixpkgs makes one fetch for each crate of the lock, and this
      # directory links to each one. A node then reads only its own crate.
      vendor = pkgs.rustPlatform.importCargoLock {
        lockFile = project + "/Cargo.lock";
        inherit outputHashes allowBuiltinFetchGit;
      };
      arguments = [
        "--profile"
        profile
      ]
      ++ lib.concatMap (package: [
        "--package"
        package
      ]) packages
      ++ lib.optionals (features != [ ]) [
        "--features"
        (lib.concatStringsSep "," features)
      ]
      ++ lib.optional noDefaultFeatures "--no-default-features"
      ++ lib.optional allFeatures "--all-features";
      # `build` plans the binaries, and `test` a graph that runs the tests.
      plannerFor =
        command:
        pydd.mkPlanner {
          name = if command == "test" then "${name}-tests" else name;
          plan = pkgs.writeText "plan.py" "import sys\nfrom pydd.rust._cargo import main\nsys.exit(main())\n";
          venv = plannerVenv;
          menu = {
            inherit
              name
              target
              subdir
              arguments
              ;
            project = "${source}";
            vendor = "${vendor}";
            cargo = "${cargo}";
            rustc = "${rustc}";
            cc = "${cc}";
            host = targetPkgs.stdenv.buildPlatform.rust.rustcTarget;
            host_cc = "${hostCc}";
            prefix = cc.targetPrefix;
            bintools = "${cc.bintools}";
            coreutils = "${pkgs.coreutils}";
            python = "${pkgs.python3}";
            script = "${../../src/pydd/rust/scripts/unit.py}";
            inherit native;
          }
          // lib.optionalAttrs (command == "test") { inherit command; };
        };
      planned = plannerFor "build";
      tested = plannerFor "test";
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
          # A development shell for the project: cargo, rustc, clippy,
          # rustfmt and rust-analyzer, and the tools and variables of every
          # crate, through stdenv's setup hooks as a nixpkgs build gets them.
          shell = pkgs.mkShell {
            name = "${name}-shell";
            nativeBuildInputs = [
              cargo
              rustc
              pkgs.clippy
              pkgs.rustfmt
              pkgs.rust-analyzer
            ];
            buildInputs = lib.unique (lib.concatLists (builtins.attrValues tools));
            env = lib.foldl' (a: b: a // b) { } (builtins.attrValues env);
          };
          # Every test of the project, from `cargo test`: a node compiles each
          # test binary, and one more runs it. A crate's doctests are one node.
          # It builds when every test passes, and holds their logs.
          tests = import ../core/root.nix {
            inherit pkgs;
            name = "${name}-tests";
            application = tested.out;
            passthru.dynamic = tested.out;
          };
          # What the planner and the nodes run on, for copying to a store.
          closure = pkgs.linkFarmFromDrvs "${name}-closure" [
            planned.closure
            vendor
            cargo
            rustc
            cc
            hostCc
            cc.bintools
            pkgs.coreutils
            pkgs.python3
          ];
        };
    };
in
{
  /**
    A Cargo project, planned at build time: one node for each unit of
    cargo's unit graph.

    Takes `project`, the directory that holds `Cargo.toml` and `Cargo.lock`.
    Returns an ordinary derivation of the project's binaries, with
    `override` over these arguments. Its `passthru` holds `planner`,
    `dynamic` (the output that the planner submits), `tests` (a derivation
    that runs every test of the project) and `closure`.
  */
  cargo = lib.makeOverridable cargo;
}
