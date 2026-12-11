/*
  Does one run hold two clusters?

  `east` and `west`, one control plane each, on one segment, grouped by
  `services.vivarium-k8s.cluster`. Two phases bring them up at the same
  time, each with its own `bring_up`. tests/k8s-clusters.py then asks
  each cluster for its Nodes, from its control plane and from the host
  through the merged `KUBECONFIG`.

  10.115: every other cluster test has its own subnet.
*/
{
  hostPkgs,
  lib,
  k8sNodes,
  mkTest,
  ...
}:
let
  node = cluster: index: {
    imports = [ k8sNodes.cp ];
    services.vivarium-k8s.cluster = cluster;
    vivarium.lan = lib.mkForce {
      network = "k8s-clusters";
      address = "10.115.0.${toString index}/24";
    };
  };
  bringUp = cluster: {
    script = ../k8s-clusters.py;
    nodes = [ cluster ];
    after = [ "boot" ];
  };
in
mkTest {
  name = "k8s-clusters";
  vivarium.recipes.kubernetes.enable = true;
  nodes.east = node "east" 1;
  nodes.west = node "west" 2;
  phases.east = bringUp "east";
  phases.west = bringUp "west";
  phases.test = {
    script = ../k8s-clusters.py;
    after = [
      "east"
      "west"
    ];
  };
  settings.kubectl = lib.getExe hostPkgs.kubectl;
}
