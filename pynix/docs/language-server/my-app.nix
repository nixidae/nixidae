# pynix-lsp: easykubenixEntry = import ./kubernetes.nix { }
{
  kubernetes.objects.default.ConfigMap.hello.data.greeting = "hi";
}
