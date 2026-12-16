{
  lib,
  runCommand,
  testEnv,
  ruff,
  zuban,
}:
let
  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../mypy.ini
      ../pyproject.toml
      ../ruff.toml
      ../ruff-strict.toml
      ./shared/ruff.toml
      ./shared/ruff-strict.toml
      # Every Python file, as `ruff check` in the tree reads them.
      (lib.fileset.fileFilter (file: file.hasExt "py") ../.)
    ];
  };

  check =
    name: script:
    runCommand "pytest-agent-${name}"
      {
        nativeBuildInputs = [
          testEnv
          ruff
          zuban
        ];
      }
      ''
        cp -r ${src}/. .
        chmod -R u+w .
        export HOME=$TMPDIR
        ${script}
        touch $out
      '';
in
{
  # `PYTEST_AGENT_NO_AUTODETECT=1`, because the plugin activates itself when
  # it finds an agent-harness variable in the environment: the gate would
  # run in agent mode from a Claude Code session and in plain mode in CI.
  # The inner sessions the tests start get a cleaned environment from the
  # suite's own autouse fixture.
  #
  # From the read-only source and not a writable copy: the query tests search
  # upward from their temporary directory for a `.pytest-agent/` store, and
  # under /build they found the one this run wrote.
  pytest = runCommand "pytest-agent-pytest" { nativeBuildInputs = [ testEnv ]; } ''
    export HOME=$TMPDIR PYTEST_AGENT_NO_AUTODETECT=1
    cd ${src}
    python -m pytest -p no:cacheprovider tests
    touch $out
  '';
  lint = check "lint" "ruff check --no-cache";
  lint-strict = check "lint-strict" "ruff check --no-cache --config ruff-strict.toml";
  format = check "format" "ruff format --check --no-cache";
  types = check "types" "zuban mypy";
}
