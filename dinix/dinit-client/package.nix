# A developer output: the AnyIO client for the dinit control socket.
#
# Nothing in default.nix reaches this, so no Python enters a dinix container
# or an uncontained run. Only the TUI and the test harness import it.
{
  lib,
  python3Packages,
  anyio ? python3Packages.anyio,
  # Another source takes the client with its own set's anyio, and dinix's
  # checks have run the tests.
  doCheck ? true,
}:

python3Packages.buildPythonPackage {
  pname = "dinit-client";
  version = "0.1.0";
  pyproject = true;

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./pyproject.toml
      ./src
      ./tests
    ];
  };

  build-system = [ python3Packages.hatchling ];
  dependencies = [ anyio ];

  inherit doCheck;
  nativeCheckInputs = [ python3Packages.pytestCheckHook ];
  pythonImportsCheck = [ "dinit_client" ];

  meta = {
    description = "AnyIO client for the dinit control socket protocol";
    license = lib.licenses.asl20;
  };
}
