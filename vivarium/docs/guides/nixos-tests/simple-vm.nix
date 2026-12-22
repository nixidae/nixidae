{
  vivarium ?
    (import (builtins.fetchTarball "https://github.com/nixidae/vivarium/archive/main.tar.gz") { }).lib,
}:
vivarium.fromNixosTest {
  name = "hello";
  nodes.machine =
    { pkgs, ... }:
    {
      environment.systemPackages = [ pkgs.hello ];
    };
  testScript = ''
    machine.wait_for_unit("multi-user.target")
    assert "Hello, world!" in machine.succeed("hello")
  '';
}
