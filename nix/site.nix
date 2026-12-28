# nixidae.org: the landing page (./landing, from nix/projects.nix), the
# repository's own pages under `repo/`, and the docs site of each project under
# `<name>/`. nixidae/nixidae#1105.
{
  lib,
  stdenvNoCC,
  python,
  sphinx,
  myst-parser,
  furo,
  jinja2,
  httpx,
  selectolax,
  writeShellApplication,
  nixvenv,
  librsvg,
  makeFontsConf,
  dejavu_fonts,
  # nix/projects.nix's groups, narrowed to the projects in `sites`.
  groups,
  # Each project's docs site, by name.
  sites,
}:
let
  pythonEnv = nixvenv {
    inherit python;
    packages = _: [
      sphinx
      myst-parser
      furo
      jinja2
      httpx
      selectolax
    ];
    executables = [
      "sphinx-build"
      "python"
    ];
  };

  # Reads every link of a built site. `docs.default` runs it over its own
  # output, and .github/workflows/links.yml runs `docs.links` on the links out.
  links = writeShellApplication {
    name = "site-links";
    text = ''exec ${lib.getExe' pythonEnv "python"} ${./site-links.py} "$@"'';
  };

  # Writes and checks what agents read: llms.txt and the Markdown of each page.
  markdown = writeShellApplication {
    name = "site-markdown";
    text = ''exec ${lib.getExe' pythonEnv "python"} ${./site-markdown.py} "$@"'';
  };
in
stdenvNoCC.mkDerivation {
  pname = "nixidae-site";
  version = "0";

  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../docs
      ./shared/sphinx_shared.py
      ./shared/nixidae_sphinx.py
      ./shared/nixidae_options.py
      ./shared/nixidae_api.py
      ./shared/nixidae_reference.py
      ./shared/nixidae_recording.py
      ./shared/nixidae_sidebar.py
      ./shared/nixidae_names.py
      ./shared/sphinx-static
      ./shared/sphinx-templates
      ./landing
      ../dotgithub/assets/nixidae.svg
    ];
  };

  nativeBuildInputs = [
    pythonEnv
    librsvg
  ];

  # The preview card's text needs a font, and the sandbox has none.
  FONTCONFIG_FILE = makeFontsConf { fontDirectories = [ dejavu_fonts ]; };

  projects = builtins.toJSON { inherit groups; };
  passAsFile = [ "projects" ];

  buildPhase = ''
    runHook preBuild
    python nix/landing/render.py "$projectsPath" "$out"
    # Every docs site's sidebar reads it: nixidae.js.
    cp "$projectsPath" "$out/projects.json"
    cp dotgithub/assets/nixidae.svg "$out/"
    cp dotgithub/assets/nixidae.svg nix/landing/
    rsvg-convert --width 1200 --height 630 --output "$out/social.png" nix/landing/social.svg
    NIXIDAE_DOCS_OFFLINE=1 sphinx-build -b html docs "$out/repo" -W
    runHook postBuild
  '';

  # Copies, not links: a Pages artifact keeps a link as a link, and a link
  # into the store points nowhere on the host that serves it.
  installPhase = ''
    runHook preInstall
    ${lib.concatStrings (
      lib.mapAttrsToList (name: site: ''
        cp -r --no-preserve=mode ${site} "$out/${name}"
      '') sites
    )}
    python nix/landing/demos.py "$projectsPath" "$out"
    ${lib.getExe markdown} write "$out" "$projectsPath"
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    ${lib.getExe links} "$out"
    ${lib.getExe markdown} check "$out"
    runHook postInstallCheck
  '';

  passthru = { inherit links markdown; };
}
