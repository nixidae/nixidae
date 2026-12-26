import ../../nix/shared/recording-shell.nix {
  pkgs = import <nixpkgs> {
    config = { };
    overlays = [ ];
  };
  packages = [ ];
}
