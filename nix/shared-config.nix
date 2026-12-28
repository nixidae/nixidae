# The files every source shares, copied into each one. nixidae/nixidae#1104.
#
# The originals live in `nix/shared/`. josh exports a source alone and a
# sandboxed check sees only the source's own store path, so each source gets
# its own copy:
#
# - the tool configuration, byte for byte, at `<source>/nix/shared/<file>`;
# - the Sphinx settings, the site builder and the option-reference builder,
#   the same way, for a source with a docs site;
# - `<source>/nix/sources.nix`, from `sources.nix.in` with the source's name,
#   and the nixpkgs overlay `nix-master.nix` that every wired source applies.
#
# It writes the project tables of two READMEs too: nix/project-tables.nix.
{
  lib,
  pkgs,
  # The sources that get the tool configuration.
  sources,
  # The sources that get `nix/sources.nix` and `nix/shared/nix-master.nix`.
  wired,
  # The sources that build a Sphinx site.
  documented,
}:
let
  toolFiles = [
    "ruff.toml"
    "ruff-anyio.toml"
    "ruff-strict.toml"
  ];

  docsFiles = [
    "sphinx_shared.py"
    "nixidae_sphinx.py"
    "nixidae_options.py"
    "nixidae_api.py"
    "nixidae_reference.py"
    "nixidae_recording.py"
    "nixidae_sidebar.py"
    "nixidae_names.py"
    "pymux_recording.py"
    "recording-shell.nix"
    "sphinx-static/nixidae.css"
    "sphinx-static/nixidae.js"
    "sphinx-static/nixidae.svg"
    "sphinx-templates/page.html"
    "sphinx-templates/sidebar/nixidae.html"
    "sphinx-templates/sidebar/nixidae-brand.html"
    "sphinx-templates/autosummary/module.rst"
    "options-json.nix"
    "options_eval.py"
    "sphinx-site.nix"
  ];

  sharedCopies =
    files:
    lib.concatMap (
      source:
      map (file: {
        path = "${source}/nix/shared/${file}";
        original = ./shared + "/${file}";
      }) files
    );

  sourcesNix =
    source:
    pkgs.writeText "sources.nix" (
      builtins.replaceStrings [ "@name@" ] [ source ] (builtins.readFile ./shared/sources.nix.in)
    );

  # Each copy as the path it has in the tree and the file it must equal.
  copies = [
    # The docs sites' mark is the organisation's.
    {
      path = "nix/shared/sphinx-static/nixidae.svg";
      original = ../dotgithub/assets/nixidae.svg;
    }
  ]
  ++ sharedCopies toolFiles sources
  ++ sharedCopies docsFiles documented
  ++ sharedCopies [ "nix-master.nix" ] wired
  ++ map (source: {
    path = "${source}/nix/sources.nix";
    original = sourcesNix source;
  }) wired
  ++ import ./project-tables.nix { inherit lib pkgs; };
in
{
  # Writes every copy.
  update = pkgs.writeShellScriptBin "shared-config-update" ''
    set -euo pipefail
    # A secondary jj workspace has no .git. nixidae/nixidae#18.
    if ! root=$(${lib.getExe pkgs.jujutsu} root 2>/dev/null) &&
      ! root=$(${lib.getExe pkgs.git} rev-parse --show-toplevel 2>/dev/null); then
      echo "shared-config-update: $PWD is in no jj workspace and no git checkout" >&2
      exit 1
    fi
    cd "$root"
    ${lib.concatMapStrings (
      { path, original }:
      ''
        mkdir -p ${dirOf path}
        cp --no-preserve=mode ${original} ${path}
      ''
    ) copies}
  '';

  # Is every copy the same bytes as its original?
  check = pkgs.runCommand "shared-config-in-step" { } ''
    ${lib.concatMapStrings (
      { path, original }:
      let
        copy = ../. + "/${path}";
      in
      ''
        if ! ${if builtins.pathExists copy then "cmp --quiet ${original} ${copy}" else "false"}; then
          echo "${path} differs from what its source under nix/ makes. Run: nix run --file . shared-config-update" >&2
          exit 1
        fi
      ''
    ) copies}
    touch $out
  '';
}
