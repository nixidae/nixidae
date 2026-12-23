{
  callPackage,
  nixvenv,
}:
callPackage ./shared/sphinx-site.nix { inherit nixvenv; } {
  name = "nixvenv";
  root = ../.;
  # The doc comments that the reference renders.
  files = [
    ../mk-app.nix
    ../nixvenv.nix
    ../python-set.nix
  ];
}
