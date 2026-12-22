{
  callPackage,
  # A venv with kappy, which autodoc imports, and Sphinx.
  docsEnv,
}:
callPackage ./shared/sphinx-site.nix { } {
  name = "kappy";
  root = ../.;
  pythonEnv = docsEnv;
}
