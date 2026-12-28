# The run itself, as a module.
#
# A guest is a NixOS configuration and always was. This is the other half:
# the run that drives them -- which phases there are, what order they go
# in, and what may be told to them from outside.
#
# It is a module and not a function argument so that a **recipe** can be
# one thing. A recipe contributes a phase, the guest configuration that
# phase needs, and the knobs it reads, in one import -- and a consumer
# reorders it, replaces its script or drops it with `lib.mkForce`, the way
# they override any other option.
#
# See docs/design/history/running-anywhere.md.
{
  config,
  lib,
  ...
}:
let
  inherit (lib) mkOption types;

  enabled = lib.filterAttrs (_: phase: phase.enable) config.phases;

  named = lib.mapAttrsToList (name: phase: phase // { inherit name; }) enabled;

  /*
    `a` must run before `b` when `b` names `a`.

    `lib.toposort` wants exactly this predicate and returns either
    `{ result }` or `{ cycle, loops }`, so a cycle between phases is an
    evaluation error naming the cycle rather than a run that deadlocks or
    quietly picks an order.
  */
  sorted = lib.toposort (a: b: lib.elem a.name b.after) named;

  /*
    An `after` that names nothing is the silent failure this guards.

    A typo there does not stop anything. The phase simply has no
    dependency, so a failure upstream does not skip it, and it runs
    against a world that was never built -- reporting a second failure
    that has nothing to do with the first. Checked here, where the answer
    is a message and not a mystery.
  */
  unknown = lib.unique (
    lib.concatMap (phase: lib.subtractLists (lib.attrNames enabled) phase.after) named
  );

  # A misspelled guest would otherwise be a phase holding nothing, which
  # runs beside everything.
  strangers = lib.unique (
    lib.concatMap (phase: lib.subtractLists (lib.attrNames config.nodes) phase.nodes) named
  );

  # Two sources for one phase's guests.
  doubled = map (phase: phase.name) (
    lib.filter (phase: phase.nodesFromDependents && phase.nodes != [ ]) named
  );

  # Neither is a phase that does nothing and passes; both is a guess.
  ambiguous = map (phase: phase.name) (
    lib.filter (phase: (phase.script == null) == (phase.pytest == null)) named
  );
in
{
  options = {
    name = mkOption {
      type = types.str;
      description = "What this run is called, in derivation names and logs.";
    };

    nodes = mkOption {
      type = types.attrsOf types.deferredModule;
      default = { };
      description = ''
        The guests, by hostname. Each is an ordinary NixOS module.

        A recipe adds to these rather than replacing them, so importing
        one brings the configuration its phase needs with it.
      '';
    };

    templates = mkOption {
      type = types.attrsOf types.deferredModule;
      default = { };
      description = ''
        Guests that do not boot with the run. A phase boots one as often
        as it likes, `await vms.launch("<template>", "<name>")`, and each
        instance gets its own index, MAC addresses and `instanceAddresses`
        slot. Each is a NixOS module, as a node is. A segment a template
        joins is a hub, so an instance can join it while frames flow.
        nixidae/nixidae#1408.
      '';
    };

    segments = mkOption {
      type = types.attrsOf (import ./segment.nix lib);
      default = { };
      example = {
        wan.mtu = 1500;
        core.hub = true;
      };
      description = ''
        The Ethernet segments' own settings, by the name an interface
        gives in `vivarium.interfaces.<name>.segment`. A segment not
        named here has the defaults. A name here that no interface
        joins is an error, so a typo does not pass silently.
      '';
    };

    defaults = mkOption {
      type = types.deferredModule;
      default = { };
      description = ''
        A NixOS module every guest imports, beside its own entry in
        `nodes`. A reusable module goes here. An option that must differ
        between guests takes no default in it, so each guest sets it or
        evaluation fails.
      '';
    };

    router = {
      enable = mkOption {
        type = types.nullOr types.bool;
        default = null;
        description = ''
          Give the run a router guest, `router.name`, and put every other
          guest's uplink (`vec0`) behind it instead of a relay of its own
          (nixidae/nixidae#1404). Each guest then has an address of its
          own, `10.0.2.(15 + vivarium.index)`, and the guests reach each
          other on `vec0`. The router runs on `router.backend`; the guests
          behind it may take any backend.

          `null`, the default, decides for the run (nixidae/nixidae#1521).
          The run gets a router when a guest sets
          `vivarium.uplink.wantsRouter`, which a cloud image does: `vsock`
          cannot serve it, and it leases `vec0` by DHCP. Every guest of
          the run then goes behind the router. On macOS a krun run or a
          `.krun` variant gets one too: there the router's uplink is
          faster than gvproxy both ways (docs/design/router-lab.md).

          `false` with a guest that is not NixOS, and has an uplink, is an
          evaluation error: only the router serves such a guest.
        '';
      };
      backend = mkOption {
        type = types.enum [
          "uml"
          "qemu"
          "krun"
        ];
        default =
          if
            lib.elem config.backend [
              "qemu"
              "krun"
            ]
          then
            config.backend
          else
            "uml";
        defaultText = lib.literalExpression ''if lib.elem backend [ "qemu" "krun" ] then backend else "uml"'';
        description = ''
          What the router guest runs on. `qemu` and `krun` need /dev/kvm,
          or HVF for krun on macOS (docs/design/router-lab.md). A run's
          `.qemu` and `.krun` variants set it to their own backend.
        '';
      };
      name = mkOption {
        type = types.str;
        default = "router";
        description = "The router guest's name in `nodes`. A guest of that name merges into it.";
      };
    };

    interactive = mkOption {
      type = types.deferredModule;
      default = { };
      description = ''
        A module merged into this run for `.driverInteractive` only, as
        nixos-test's `interactive`: a debug package on a guest, a longer
        timeout. It may set anything the run itself sets.
      '';
    };

    backend = mkOption {
      # Each guest checks the name against its own `vivarium.backendNames`.
      type = types.str;
      default = "uml";
      description = ''
        What the guests become. `uml` needs nothing of the host; `qemu`
        and `krun` need /dev/kvm and are much faster. A phase script never knows
        which it got, and neither does a node configuration.
      '';
    };

    phases = mkOption {
      default = { };
      description = ''
        The work, by name. Each phase is a Python module exporting one
        `test` coroutine or a pytest run, and the runner runs them in the
        order worked out from `after`.
      '';
      type = types.attrsOf (
        types.submodule (
          { name, ... }:
          {
            options = {
              enable = mkOption {
                type = types.bool;
                default = true;
                description = "Whether to run this phase at all.";
              };

              script = mkOption {
                type = types.nullOr types.path;
                default = null;
                description = ''
                  A Python module exporting `async def test(vms: Machines)`.

                  Imported, not executed as a script, so it may import
                  whatever it likes and zuban can check it. Set this or
                  `pytest`, not both.
                '';
              };

              pytest = mkOption {
                default = null;
                description = ''
                  Run pytest against the guests instead of a script.

                  Each guest is a fixture named after it and `vms` is all
                  of them. A test or fixture may be `async def` and
                  awaits `Machine` directly:

                      async def test_hostname(one: Machine) -> None:
                          assert (await one.succeed("hostname")).stdout == "one"

                  Every test is an event and a JUnit case of its own, and
                  every command and journal entry names the test that
                  caused it.
                '';
                example = lib.literalExpression ''
                  { tests = ./tests/guest; args = [ "-x" ]; }
                '';
                type = types.nullOr (
                  types.submodule {
                    options = {
                      tests = mkOption {
                        type = types.path;
                        description = "A test file, or a directory of them with its conftest.py.";
                      };
                      args = mkOption {
                        type = types.listOf types.str;
                        default = [ ];
                        example = [
                          "-k"
                          "not slow"
                        ];
                        description = ''
                          Given to pytest. `vivarium run ... -- <args>` adds to
                          these by hand; a knob adds to them in a check.
                        '';
                      };
                    };
                  }
                );
              };

              after = mkOption {
                type = types.listOf types.str;
                default = [ ];
                example = [ "cluster" ];
                description = ''
                  Phases that must run first.

                  This is a real dependency and not a hint about order.
                  When one of these fails, this phase is **skipped** --
                  running it against a world that was never built gives a
                  second failure that says nothing. So name what this
                  actually needs, not what happens to come first.
                '';
              };

              nodes = mkOption {
                type = types.listOf types.str;
                default = [ ];
                example = [ "server" ];
                description = ''
                  The guests this phase uses. Empty is every guest.

                  Phases whose guests do not overlap run at the same
                  time once their `after` has finished; a phase holding
                  every guest runs alone. So a session gets parallel
                  phases by saying what each phase touches, and a
                  session that says nothing runs one phase at a time.

                  The script's `vms` holds only these guests, so a
                  phase that reaches past its declaration fails on the
                  name. A pytest phase always runs alone: pytest is not
                  reentrant in one process.
                '';
              };

              always = mkOption {
                type = types.bool;
                default = false;
                description = ''
                  Run even when something in `after` failed.

                  `after` normally means two things at once: run me later,
                  and do not bother if that failed. A phase that collects
                  evidence wants only the first. A journal is most wanted
                  on the run where something broke, and one ordered after
                  everything would otherwise be skipped by the very
                  failure it exists to explain.

                  A failure is not passed on through such a phase either,
                  so nothing after it is skipped on account of something
                  before it.
                '';
              };

              nodesFromDependents = mkOption {
                type = types.bool;
                default = false;
                description = ''
                  Take the guests of the phases after this one, in place
                  of `nodes`. Under `--only` these are the guests of the
                  phases that still run; in a full run, every guest. The
                  `boot` recipe sets it.
                '';
              };

              timeout = mkOption {
                type = types.nullOr types.ints.positive;
                default = null;
                example = 600;
                description = ''
                  Seconds the phase may run before it fails. Null has no
                  limit. A pytest phase fails its running test at the
                  limit and runs no more tests. The limit stops a test at
                  an `await`: a sync test or a blocking call runs on until
                  it returns, and the phase then fails.
                '';
              };

              description = mkOption {
                type = types.str;
                default = name;
                description = "One line, for `vivarium phases` and the report.";
              };
            };
          }
        )
      );
    };

    knobs = mkOption {
      default = { };
      description = ''
        What this run may be told from outside, by name.

        Nix resolves each one while evaluating, so a knob can change what
        is *built* -- a phase order, a guest's memory, an image -- which
        nothing read at run time can do. Under a pure evaluation
        `builtins.getEnv` answers `""`, which is the same as unset, so a
        flake consumer and a sandboxed check both get the declared
        default with no special case.
      '';
      example = lib.literalExpression ''
        knobs.scenarios = { env = "SCENARIOS"; default = "all"; };
      '';
      type = types.attrsOf (
        types.submodule (
          { name, ... }:
          {
            options = {
              env = mkOption {
                type = types.str;
                default = "UML_${lib.toUpper (builtins.replaceStrings [ "-" ] [ "_" ] name)}";
                defaultText = lib.literalMD "`UML_` and the knob's name in upper case";
                description = "The environment variable that sets this knob.";
              };

              default = mkOption {
                type = types.str;
                default = "";
                description = ''
                  What the knob is worth when the variable is unset --
                  which is always the case inside a build sandbox, so this
                  is what the check runs.
                '';
              };

              description = mkOption {
                type = types.str;
                default = name;
                description = "One line, printed with the value at run time.";
              };
            };
          }
        )
      );
    };

    pythonPath = mkOption {
      type = types.listOf types.path;
      default = [ ];
      example = lib.literalExpression "[ ./tests/lib ]";
      description = ''
        Directories every phase script can import from, and that zuban
        reads when it checks them.

        A phase script is copied into the store on its own, so a helper
        module beside it is not beside it any more. Name the directory
        that holds the helpers here instead. Explicit on purpose: copying
        whatever directory a script sits in would copy a whole repository
        for a script at its root.
      '';
    };

    trust.roots = mkOption {
      type = types.listOf types.path;
      default = [ ];
      example = lib.literalExpression ''[ "''${platformCa}/tls.crt" ]'';
      description = ''
        PEM files of CAs the host trusts for this run, beside the lab root:
        a CA the guests' own services sign with, made before the run.
        They go into `access/ca.pem` and `access/ca-bundle.pem` when the
        run starts, so `vivarium shell` and `vivarium browser` trust them.

        vivarium constrains none of them. A CA whose key is in the store
        signs for any name it is not constrained from: give it X.509 name
        constraints, as the lab CA has.
      '';
    };

    python.packages = mkOption {
      type = types.listOf types.package;
      default = [ ];
      example = lib.literalExpression "[ pkgs.python3Packages.kubernetes ]";
      description = ''
        Python packages the phase scripts import beyond `vivarium_runner`.

        `vivarium-runner` runs in one venv that holds these, each guest's
        `vivarium.python.packages` and the runner itself. The type
        check reads the same venv, so what a script imports at run time
        is what zuban checks it against.

        Build them for `pkgs.python3`, the interpreter of that venv.
      '';
    };

    cacheFailures = mkOption {
      type = types.bool;
      default = false;
      example = true;
      description = ''
        Whether a failed sandboxed run may come from a binary cache.

        Off, a machine that does not have the run boots the guests again. The
        reason can be outside the inputs that Nix hashes: a limit of the host,
        its kernel, or its speed. Turn it on for a test whose result depends on
        its inputs alone, so that a known failure costs no second run. A pass
        comes from a cache either way.

        The environment variable `VIVARIUM_CACHE_FAILURES`, `1` or `0`,
        replaces this for every test of an evaluation that is not pure. The
        value is part of the test's derivations: a test with it on and one
        with it off have different store paths, and neither answers for the
        other, not for a pass either.
      '';
    };

    timeout = mkOption {
      type = types.nullOr types.ints.positive;
      default = null;
      example = 1800;
      description = ''
        Seconds the whole run may take: the guests' boot and every phase.
        Null has no limit. At the limit the run ends as `ctl stop` ends it:
        the guests go down and the evidence stays. Its verdict is `timed
        out`, its exit status and its `status` file are 8, and the check
        fails.

        Time spent at a pause, or `ready` under `--hold`, does not count. A
        phase that blocks and never returns cannot hold the run up: 60
        seconds after the limit a watchdog writes the verdict and ends the
        process, and the guests with it.

        `--timeout SECONDS` replaces this for one run by hand, and 0 is no
        limit. The environment variable `VIVARIUM_TIMEOUT` replaces it for
        every sandboxed run of an evaluation that is not pure. The value is
        part of the test's derivations, so a pass under one limit does not
        answer for another.
      '';
    };

    unsandboxed = mkOption {
      type = types.bool;
      default = false;
      internal = true;
      description = ''
        Whether the check's run has no build sandbox. `.unsandboxed` sets
        it.
      '';
    };

    typeCheck = {
      enable = mkOption {
        type = types.bool;
        default = true;
        example = false;
        description = ''
          Run zuban over every phase script, as an input of the run.

          A script is Python that nothing imports until the guests have
          booted, so a typo in it otherwise costs a boot to find. The
          check takes seconds.
        '';
      };

      strict = mkOption {
        type = types.bool;
        default = true;
        example = false;
        description = ''
          Use mypy's `strict` mode.

          Off, an unannotated function is still an error, because mypy
          checks nothing inside one.
        '';
      };

      ignore = mkOption {
        type = types.listOf types.str;
        default = [ ];
        example = lib.literalExpression ''[ "import-not-found" ]'';
        description = ''
          mypy error codes to turn off for every script. They go to
          `disable_error_code` in the generated `mypy.ini`. Use it for a
          check that is right about something the author cannot fix, such
          as an import that exists only inside a guest.
        '';
      };
    };

    settings = mkOption {
      type = types.attrs;
      default = { };
      description = ''
        Values only Nix knows that a phase needs -- a version, an image
        tag, a store path.

        A store path in here is a dependency like any other: the JSON
        carries its context, so the derivation builds it and the guest
        reads it from the host's store.
      '';
    };

    resolved = mkOption {
      internal = true;
      readOnly = true;
      type = types.attrs;
      description = "Each knob's value and where the value came from.";
    };

    ordered = mkOption {
      internal = true;
      readOnly = true;
      type = types.listOf types.attrs;
      description = "The enabled phases, sorted.";
    };

    # Declared here rather than imported: this is `evalModules`, not a
    # NixOS system, so nothing else brings the option in and nothing else
    # evaluates it. `lib.nix` is what turns a false one into an error.
    assertions = mkOption {
      internal = true;
      default = [ ];
      type = types.listOf (
        types.submodule {
          options = {
            assertion = mkOption { type = types.bool; };
            message = mkOption { type = types.str; };
          };
        }
      );
    };
  };

  config = {
    assertions = [
      {
        assertion = enabled != { };
        message =
          "vivarium: run '${config.name}' has no enabled phase, so it has nothing to pass."
          + " The `boot` recipe is on unless a run turns it off.";
      }
      {
        assertion = unknown == [ ];
        message =
          "vivarium: these phases are named in an `after` and do not exist: "
          + lib.concatStringsSep ", " unknown
          + ". A phase that depends on nothing is not skipped when its"
          + " dependency fails, so this would be silent.";
      }
      {
        assertion = strangers == [ ];
        message =
          "vivarium: these guests are named in a phase's `nodes` and are not in `nodes`: "
          + lib.concatStringsSep ", " strangers;
      }
      {
        assertion = doubled == [ ];
        message =
          "vivarium: these phases set both `nodes` and `nodesFromDependents`: "
          + lib.concatStringsSep ", " doubled;
      }
      {
        assertion = ambiguous == [ ];
        message =
          "vivarium: each phase sets exactly one of `script` and `pytest`; these do not: "
          + lib.concatStringsSep ", " ambiguous;
      }
    ];

    resolved = lib.mapAttrs (
      _: knob:
      let
        fromEnv = builtins.getEnv knob.env;
      in
      {
        value = if fromEnv == "" then knob.default else fromEnv;
        source = if fromEnv == "" then "default" else "environment";
        inherit (knob) env;
      }
    ) config.knobs;

    ordered =
      if sorted ? cycle then
        throw (
          "vivarium: the phases in run '${config.name}' depend on each other in a cycle: "
          + lib.concatMapStringsSep " -> " (phase: phase.name) sorted.cycle
        )
      else
        sorted.result;
  };
}
