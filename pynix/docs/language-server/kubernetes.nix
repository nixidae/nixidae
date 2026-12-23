{
  pkgs ? import <nixpkgs> { },
}:
let
  easykubenix =
    import (builtins.fetchTarball "https://github.com/nixidae/easykubenix/archive/main.tar.gz")
      { };
  deployment = easykubenix.lib.easykubenix {
    inherit pkgs;
    modules = [ ./my-app.nix ];
  };
in
{
  moduleSystem = deployment.passthru.eval;
  openApiSchemaPath = builtins.fetchurl {
    url = "https://raw.githubusercontent.com/kubernetes/kubernetes/release-1.33/api/openapi-spec/swagger.json";
    sha256 = "sha256-KvWr+YVUrxWZ5RbzH38WmAheb6oSuBZAH1acCXuffvY=";
  };
}
