{
  callPackage,
  nixvenv,
  # autodoc imports havsorm, and havsorm imports Salt.
  havsorm,
  salt,
}:
callPackage ./shared/sphinx-site.nix { inherit nixvenv; } {
  name = "havsorm";
  root = ../.;
  packages = [
    havsorm
    salt
  ];
  files = [ ../tests/fleet/srv/orch/deploy.sls ];
}
