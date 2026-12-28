{
  lib,
  stdenvNoCC,
  python,
  sphinx,
  myst-parser,
  furo,
  nixvenv,
}:
let
  pythonEnv = nixvenv {
    inherit python;
    packages = _: [
      sphinx
      myst-parser
      furo
    ];
    executables = [ "sphinx-build" ];
  };
in
stdenvNoCC.mkDerivation {
  pname = "pynix-review-docs";
  version = "0";

  # `docs/index.md` includes the README.
  # Rooted at pynix, whose shared Sphinx settings `docs/conf.py` reads.
  src = lib.fileset.toSource {
    root = ../..;
    fileset = lib.fileset.unions [
      ../README.md
      ../docs
      ../../nix/shared/sphinx_shared.py
      ../../nix/shared/nixidae_sphinx.py
      ../../nix/shared/nixidae_options.py
      ../../nix/shared/nixidae_api.py
      ../../nix/shared/nixidae_reference.py
      ../../nix/shared/nixidae_recording.py
      ../../nix/shared/nixidae_sidebar.py
      ../../nix/shared/nixidae_names.py
      ../../nix/shared/sphinx-static
      ../../nix/shared/sphinx-templates
    ];
  };

  nativeBuildInputs = [ pythonEnv ];

  buildPhase = ''
    runHook preBuild
    cd pynix-review
    NIXIDAE_DOCS_OFFLINE=1 sphinx-build -b html docs "$out" -W
    runHook postBuild
  '';

  dontInstall = true;
}
