{
  lib,
  callPackage,
  nixvenv,
  graphviz,
}:
callPackage ./shared/sphinx-site.nix { inherit nixvenv; } {
  name = "pydd";
  root = ../.;
  tools = [ graphviz ];
  # The arguments and the functions of the reference, and what autodoc imports.
  files = [
    (lib.fileset.fileFilter (file: file.hasExt "nix") ../lib)
    ../src/pydd/__init__.py
    ../src/pydd/core
  ];
}
