let
  pydd =
    (import (builtins.fetchTarball "https://github.com/nixidae/pydd/archive/main.tar.gz") { })
    .lib.recursive;
in
{
  app = pydd.python.uv {
    project = ./.;
    application = "hello";
    fromSdist = [ "hello" ];
    groups = [ ];
  };

  inherit (pydd.python.uv { project = ./.; }) shell;
}
