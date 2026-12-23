{
  vivarium ?
    (import (builtins.fetchTarball "https://github.com/nixidae/vivarium/archive/main.tar.gz") { }).lib,
}:
{
  demo = vivarium.mkTest {
    name = "demo";
    vivarium.recipes.kubernetes.enable = true;
    nodes.cp = {
      services.vivarium-k8s = {
        enable = true;
        role = "control-plane";
      };
      vivarium.memory = "2560M";
      vivarium.diskSize = 2048;
      vivarium.lan = {
        network = "k8s";
        address = "10.100.0.1/24";
      };
    };
    phases.cluster = {
      script = ./cluster.py;
      after = [ "boot" ];
    };
  };
}
