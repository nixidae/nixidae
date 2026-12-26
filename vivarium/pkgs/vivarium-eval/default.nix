# The `vivarium` CLI, built on huggorm: run by name, phases, switch, ctl,
# monitor, and `vivarium-mcp`. The package keeps the name `vivarium-eval`.
#
# On huggorm's Python set rather than nixpkgs' python3Packages, because
# one interpreter has to hold huggorm, `vivarium` and `vivarium_runner`
# together. `vivarium` and `vivarium-runner` are lifted into that set
# from their own pyproject.toml, as easykubenix does for `ekn`.
#
# Nothing a test needs depends on this. `mkTest` and every check use the
# nixpkgs build of the runner, `vivarium-runner`, so `nix build` and
# `nix run` of a test never build huggorm -- the sandboxed path must not
# evaluate anyway. The dev shells that run tests carry this CLI.
{
  pkgs,
  sources,
  # The huggorm lane to link; null is huggorm's default lane.
  lane ? null,
}:
let
  inherit (pkgs) lib;

  # The umbrella's sources, handed on, as easykubenix does: from a store
  # path huggorm would otherwise find no umbrella and fetch its own.
  huggorm = import sources.huggorm { inherit pkgs sources; };
  huggormLane = huggorm.lanes.${if lane == null then huggorm.lib.defaultLane else lane};
  inherit ((import sources.nixvenv { inherit pkgs sources; }).lib) ps mkApp;

  projects = {
    vivarium-agent = ../vivarium-agent;
    vivarium-runner = ../vivarium-runner;
    vivarium-ca = ../vivarium-ca;
    vivarium-socks = ../vivarium-socks;
    vivarium = ../vivarium;
    vivarium-eval = ./.;
  };

  docsProjects = projects // {
    vivarium-k8s = ../vivarium-k8s;
  };

  projectsOverlay =
    roots: pySelf: _pyPrev:
    lib.mapAttrs (
      _: projectRoot:
      pySelf.callPackage (ps.mkProject {
        inherit projectRoot;
        python = huggormLane.python3;
      }) { }
    ) roots;

  pythonSet = huggormLane.pythonSetWith {
    projectRoots = lib.attrValues projects;
    overlay = projectsOverlay projects;
  };

  app = mkApp {
    name = "vivarium-eval";
    program = "vivarium";
    inherit pythonSet;
    # `vivarium browser` puts the lab root in an NSS database with certutil.
    pathInputs = [ pkgs.nss.tools ];
  };

  # A Python with `vivarium`, the pytest plugin and pytest: what a dev
  # shell puts on PATH to run `pytest` against guests (nixidae/nixidae#1413).
  env = pythonSet.mkVirtualEnv "vivarium-env" { vivarium-eval = [ ]; };

  # What the docs site imports: the command's parser, `Machine`, `vivarium_k8s`.
  docsEnv =
    (huggormLane.pythonSetWith {
      projectRoots = lib.attrValues docsProjects;
      overlay = projectsOverlay docsProjects;
      nixpkgsRoots = with huggormLane.python3.pkgs; [
        sphinx
        myst-parser
        furo
        # `vivarium_k8s` needs the fork, and nixpkgs has no kr8s.
        (callPackage "${sources.kappy}/nix/kr8s.nix" { src = sources.kr8s; })
      ];
    }).mkVirtualEnv
      "vivarium-docs-env"
      {
        vivarium-eval = [ ];
        vivarium-k8s = [ ];
        sphinx = [ ];
        myst-parser = [ ];
        furo = [ ];
      };

  # pyproject-nix builds a wheel and runs nothing, so the tests and the
  # type check are run here, in the same environment the app gets.
  tests =
    pkgs.runCommand "vivarium-eval-tests"
      {
        nativeBuildInputs = [
          env
          pkgs.zuban
        ];
      }
      ''
        cp -r --no-preserve=mode ${
          lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [
              (lib.fileset.fileFilter (file: file.hasExt "py") ./tests)
              (lib.fileset.fileFilter (file: file.hasExt "py") ./vivarium_eval)
              ./mypy.ini
            ];
          }
        }/. .
        export HOME=$TMPDIR
        zuban mypy --python-executable ${env}/bin/python
        python -m pytest -p no:cacheprovider tests
        touch $out
      '';
in
app.overrideAttrs (old: {
  meta = (old.meta or { }) // {
    mainProgram = "vivarium";
  };
  passthru = (old.passthru or { }) // {
    inherit
      docsEnv
      env
      tests
      pythonSet
      ;
  };
})
