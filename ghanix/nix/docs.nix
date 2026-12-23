{
  callPackage,
  nixvenv,
  # The options page's JSON. See ../default.nix.
  optionsJson,
}:
callPackage ./shared/sphinx-site.nix { inherit nixvenv; } {
  name = "ghanix";
  root = ../.;
  # The doc comments that the reference pages render.
  files = [
    ../default.nix
    ../matrix.nix
    ../schema.nix
    ../steps.nix
  ];
  inherit optionsJson;
}
