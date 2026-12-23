# That each node of a graph under a source's `docs/`, and each file that an
# architecture page names, is code that exists. doc-graphs.py says how.
{
  lib,
  runCommand,
  python3,
  graphviz,
  sources,
}:
let
  members = lib.attrNames (import ./members.nix);
in
runCommand "nixidae-doc-graphs"
  {
    nativeBuildInputs = [
      python3
      graphviz
    ];
  }
  ''
    python3 ${./doc-graphs.py} dot ${
      lib.escapeShellArgs (map (name: "${name}=${sources.${name}}") members)
    }
    touch $out
  ''
