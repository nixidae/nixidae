# `k8s` on SMP UML kernels at two processors each. `k8s` covers the
# uniprocessor kernel, UML's default. The other backends ignore `uml.smp`.
{
  pkgs,
  mkTest,
  k8sNodes,
  k8sConfig,
  ...
}:
mkTest {
  name = "k8s-smp";
  phases.test = {
    script = ../k8s.py;
    after = [ "boot" ];
  };
  nodes = k8sNodes;
  defaults.vivarium = {
    uml.smp = true;
    cpus = 2;
  };
  vivarium.recipes.kubernetes.enable = true;
  settings = {
    inherit (k8sConfig.services.vivarium-k8s) podSubnet workloadImage;
    kubernetesVersion = pkgs.kubernetes.version;
  };
}
