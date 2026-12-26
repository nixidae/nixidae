let
  vivarium = import <vivarium> { };
in
{
  web = vivarium.lib.mkTest {
    name = "web";
    nodes.server = {
      services.nginx = {
        enable = true;
        defaultHTTPListenPort = 8080;
        virtualHosts.localhost.locations."/".return = "200 'hello'";
      };
    };
    phases.check = {
      script = ./check.py;
      after = [ "boot" ];
    };
  };
}
