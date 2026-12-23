{
  callPackage,
  # A venv with pytest-agent, whose options and commands the reference reads,
  # and Sphinx.
  docsEnv,
}:
callPackage ./shared/sphinx-site.nix { } {
  name = "pytest-agent";
  root = ../.;
  pythonEnv = docsEnv;
  # The reference shows its list of variables.
  files = [ ../src/pytest_agent/_harness_detect.py ];
}
