let
  pynix = import ../../default.nix { };
  pkgs = import <nixpkgs> {
    config = { };
    overlays = [ ];
  };
in
import ../../nix/shared/recording-shell.nix {
  inherit pkgs;
  packages = [
    pkgs.jq
    pkgs.neovim
    pynix.packages.pynix
    pynix.packages.pynix-lsp
  ];
  environment = "export PYNIX_STORE=$HOME/store";
}
