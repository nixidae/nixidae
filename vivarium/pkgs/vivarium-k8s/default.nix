{
  lib,
  python3Packages,
  vivarium-runner,
  # The fork nixidae pins (kappy/nix/kr8s.nix).
  kr8s,
}:

python3Packages.buildPythonPackage {
  pname = "vivarium-k8s";
  version = "0.1.0";

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./pyproject.toml
      ./tests
      ./vivarium_k8s
    ];
  };

  pyproject = true;

  build-system = [ python3Packages.hatchling ];
  dependencies = [
    vivarium-runner
    python3Packages.anyio
    python3Packages.cryptography
    python3Packages.httpx
    kr8s
    python3Packages.pyyaml
  ];

  nativeCheckInputs = [ python3Packages.pytestCheckHook ];
  pythonImportsCheck = [ "vivarium_k8s" ];

  meta = {
    description = "Bring a kubeadm cluster up on vivarium guests";
    license = lib.licenses.asl20;
    platforms = lib.platforms.linux ++ lib.platforms.darwin;
  };
}
