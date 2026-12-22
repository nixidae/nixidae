{
  pkgs ? import <nixpkgs> { },
}:
{
  fmt = pkgs.writeShellApplication {
    name = "fmt";
    runtimeInputs = [ pkgs.nixfmt ];
    text = ''nixfmt "$@" ./*.nix'';
    meta.description = "Format the Nix files";
  };

  lint.nix = pkgs.writeShellApplication {
    name = "lint-nix";
    runtimeInputs = [ pkgs.statix ];
    text = ''statix check "$@"'';
    meta.description = "Look for mistakes in the Nix files";
  };
}
