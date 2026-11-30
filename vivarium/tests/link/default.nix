/*
  Slow and long links (nixidae/nixidae#1691). The router shapes `a`'s
  and `c`'s uplinks, each direction its own; `c` shapes its own `vec1`.
  `d` has no router: it shapes its own `vec0`. `b` has a plain cable, so
  a round trip from `b` to `c` is the negative control. ../link.py.
*/
{
  pkgs,
  mkTest,
  ...
}:
let
  tools = {
    environment.systemPackages = [
      pkgs.curl
      pkgs.iperf3
    ];
    networking.firewall.enable = false;
  };
in
mkTest {
  name = "link";
  vivarium.recipes.lab.enable = true;
  nodes.a = {
    imports = [ tools ];
    vivarium.uplink.link = {
      send.delay = "10ms";
      receive.delay = "30ms";
    };
    vivarium.lan = {
      network = "slow";
      address = "10.120.0.1/24";
    };
  };
  nodes.b = tools;
  nodes.c = {
    imports = [ tools ];
    vivarium.uplink.link = {
      rate = "20mbit";
      send.rate = "5mbit";
    };
    vivarium.lan = {
      network = "slow";
      address = "10.120.0.2/24";
      link.delay = "30ms";
    };
  };
  nodes.d = {
    imports = [ tools ];
    vivarium.uplink = {
      proxy = "vsock";
      link.delay = "25ms";
    };
  };
  phases.links = {
    script = ../link.py;
    after = [ "lab" ];
  };
  # Without the router: `Machine.link` reaches it through the routed guest.
  phases.runtime = {
    script = ../link.py;
    after = [ "links" ];
    nodes = [
      "a"
      "b"
      "c"
      "d"
    ];
  };
}
