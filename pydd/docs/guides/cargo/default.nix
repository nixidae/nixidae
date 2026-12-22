let
  pydd =
    (import (builtins.fetchTarball "https://github.com/nixidae/pydd/archive/main.tar.gz") { })
    .lib.recursive;
in
pydd.rust.cargo {
  project = ./.;
}
