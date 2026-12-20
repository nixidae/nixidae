{
  callPackage,
  nixvenv,
  # The options page's JSON. See ../default.nix.
  optionsJson,
}:
callPackage ./shared/sphinx-site.nix { inherit nixvenv; } {
  name = "ghanix";
  root = ../.;
  # `docs/usage.md` includes the README.
  files = [ ../README.md ];
  inherit optionsJson;
}
