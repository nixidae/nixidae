# The tools of the recordings, and nothing of your own machine. pymux comes from your PATH.
let
  pynix = import ../../default.nix { };
  pkgs = import <nixpkgs> {
    config = { };
    overlays = [ ];
  };
in
pkgs.mkShellNoCC {
  packages = [
    pkgs.bashInteractive
    pkgs.jq
    pkgs.neovim
    pkgs.python3
    pynix.packages.pynix
    pynix.packages.pynix-lsp
  ];
  # A store of its own builds here, so no name of a remote builder is in the recording.
  shellHook = ''
    # pynix opens no list for an AI agent.
    unset AI_AGENT CLAUDECODE CLAUDE_CODE CURSOR_AGENT GEMINI_CLI OPENCODE
    unset PYMUX TMUX XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME
    export HOME=$(mktemp --directory --tmpdir=/tmp pynix-recording.XXXXXX)
    # The paths of a store are read-only. A program that still ends can write one more file.
    trap "chmod --recursive u+w $HOME; rm --recursive --force $HOME || rm --recursive --force $HOME" EXIT
    export NIX_PATH=nixpkgs=${toString pkgs.path}
    export NIX_CONFIG=$'builders =\nsecret-key-files ='
    export PYNIX_STORE=$HOME/store
  '';
}
