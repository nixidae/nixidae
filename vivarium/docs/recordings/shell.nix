let
  vivarium = import ../../default.nix { };
  pkgs = import <nixpkgs> {
    config = { };
    overlays = [ ];
  };
in
import ../../nix/shared/recording-shell.nix {
  inherit pkgs;
  packages = [
    pkgs.nix
    vivarium.packages.vivarium
  ];
  # web/default.nix imports this checkout.
  environment = "export NIX_PATH=$NIX_PATH:vivarium=${toString ../..}";
}
