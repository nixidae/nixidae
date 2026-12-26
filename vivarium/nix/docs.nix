{
  callPackage,
  graphviz,
  # A venv with Sphinx, and the packages whose API and commands the pages show.
  docsEnv,
  # The options pages' JSON, by source. See ../default.nix.
  optionsJson,
}:
callPackage ./shared/sphinx-site.nix { } {
  name = "vivarium";
  root = ../.;
  pythonEnv = docsEnv;
  tools = [ graphviz ];
  files = [
    # docs/library.md renders its doc comments.
    ../lib.nix
    # docs/examples/ shows these.
    ../examples/web-devenv/README.md
    ../examples/k8s-devenv/README.md
    ../examples/ipsec/README.md
    ../examples/frr-clos/default.nix
    ../examples/routeros-lab/README.md
    ../examples/routeros-lab/topology.dot
  ];
  inherit optionsJson;
  recordings = true;
}
