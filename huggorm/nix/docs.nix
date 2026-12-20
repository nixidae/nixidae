{
  callPackage,
  nixvenv,
  # The huggorm packages the API reference imports.
  packages,
}:
callPackage ./shared/sphinx-site.nix { inherit nixvenv; } {
  name = "huggorm";
  root = ../.;
  inherit packages;
}
