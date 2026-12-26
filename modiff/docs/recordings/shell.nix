let
  modiff = import ../../default.nix { };
in
import ../../nix/shared/recording-shell.nix {
  pkgs = import <nixpkgs> {
    config = { };
    overlays = [ ];
  };
  packages = [ modiff.packages.default ];
}
