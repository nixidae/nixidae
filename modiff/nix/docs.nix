{
  callPackage,
  runCommand,
  # A venv with modiff, whose parser and key bindings the reference reads, and
  # Sphinx.
  docsEnv,
}:
callPackage ./shared/sphinx-site.nix { } {
  name = "modiff";
  root = ../.;
  recordings = true;
  pythonEnv = docsEnv;
  pages."keys.md" = runCommand "modiff-keys.md" { } ''
    ${docsEnv}/bin/python ${./keys_page.py} > $out
  '';
}
