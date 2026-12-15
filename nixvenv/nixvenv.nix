{
  lib,
  buildEnv,
  makeBinaryWrapper,
  runCommand,
  writeTextDir,
}:
/**
  A Python interpreter that starts as a real venv: `sys.prefix` is the venv,
  `sys.executable` points into it, and subprocesses of `sys.executable` see
  the same packages. No PYTHONPATH, no NIX_PYTHONPATH.

  The venv's `bin/` holds the interpreter (`python`, `python3`,
  `python3.X`) and a script for every console and GUI entry point of the
  packages, each starting inside the venv. `executables` picks which of them
  appear in `$out/bin`. The venv itself is `$out/lib/venv`.

  # Inputs

  `python`
  : The interpreter, e.g. `pkgs.python3`.

  `packages`
  : `ps: [ ps.anyio ... ]`, as for `python.withPackages`.

  `executables`
  : Attribute set from a name in the venv's `bin/` to the name in `$out/bin`.
    `null` keeps the name. Default `{ python = null; }`. A list of names is
    shorthand for every one mapped to `null`.

  `editable`
  : Source directories the venv imports from in place, through a `.pth` file:
    an edit there reaches the next import with no rebuild. Each one is a path
    or an absolute string outside the store; a path is not copied. Default
    `[ ]`.

  `interpreter`
  : The interpreter the venv runs, in place of `python`. `packages` still
    come from `python.pkgs`, so it must have `python`'s ABI: the same
    `libPrefix`. For an instrumented build of `python` (a sanitizer) that
    runs what the plain one built. Default `python`.

  # Example

  ```nix
  nixvenv {
    python = pkgs.python3;
    packages = ps: [ ps.httpx ps.pytest ];
    executables = { python = "agent-python"; pytest = null; httpx = "httpx-cli"; };
  }
  ```
*/
{
  python,
  packages ? _: [ ],
  executables ? {
    python = null;
  },
  editable ? [ ],
  interpreter ? python,
}:
let
  roots = packages python.pkgs;
  # requiredPythonModules keeps only modules whose `pythonModule` is `python`
  # itself, so a package built for another interpreter, even of the same
  # version, would leave the venv without a word (nixidae/nixidae#1357).
  foreign = lib.filter (p: p ? pythonModule && p.pythonModule != python) roots;
  modules = python.pkgs.requiredPythonModules roots;
  editableDirs = map toString editable;
  inStore = lib.filter (d: lib.hasPrefix builtins.storeDir d || !lib.hasPrefix "/" d) editableDirs;
  site = buildEnv {
    name = "${python.name}-venv-site";
    paths =
      modules
      ++ lib.optional (editable != [ ]) (
        writeTextDir "${python.sitePackages}/nixvenv-editable.pth" (lib.concatLines editableDirs)
      );
    pathsToLink = [ "/${python.sitePackages}" ];
  };
  executable = "${interpreter}/bin/${interpreter.executable}";
  # Writes the entry-point scripts. On `python`, not `interpreter`: a
  # script's shebang names the venv's own python anyway, and `interpreter`
  # may be a slow instrumented build.
  entryPoints = "${python}/bin/${python.executable}";
  interpreterNames = [
    "python"
    "python3"
    "python${interpreter.pythonVersion}"
  ];

  exposed = lib.mapAttrs (from: to: if to == null then from else to) (
    if lib.isList executables then lib.genAttrs executables (_: null) else executables
  );
  targets = lib.attrValues exposed;
  duplicates = lib.unique (lib.filter (t: lib.count (x: x == t) targets > 1) targets);

  expose =
    from: to:
    if lib.elem from interpreterNames then
      # CPython looks for pyvenv.cfg beside argv[0] without resolving
      # symlinks, so a profile link to bin/python would start outside the
      # venv. argv[0] must name the venv's own python.
      ''
        makeBinaryWrapper ${executable} $out/bin/${lib.escapeShellArg to} \
          --argv0 $venv/bin/${lib.escapeShellArg from}
      ''
    else
      # A script's shebang names the venv's python, so a link is enough.
      ''
        if [ ! -e $venv/bin/${lib.escapeShellArg from} ]; then
          echo "nixvenv: no executable '${from}' in the venv; it has:" >&2
          ls $venv/bin >&2
          exit 1
        fi
        ln -s $venv/bin/${lib.escapeShellArg from} $out/bin/${lib.escapeShellArg to}
      '';
in
assert lib.assertMsg (
  duplicates == [ ]
) "nixvenv: executables maps several names to ${lib.concatStringsSep ", " duplicates}";
assert lib.assertMsg (inStore == [ ])
  "nixvenv: editable takes absolute paths outside the store, not ${lib.concatStringsSep ", " inStore}";
assert lib.assertMsg (foreign == [ ]) (
  "nixvenv: built for another interpreter than ${python}, so the venv would leave them out: "
  + lib.concatMapStringsSep ", " (p: "${p.name or "?"} (for ${p.pythonModule})") foreign
);
assert lib.assertMsg (interpreter.libPrefix == python.libPrefix)
  "nixvenv: interpreter is ${interpreter.libPrefix}, and the packages are built for ${python.libPrefix}";
runCommand "${interpreter.name}-venv"
  {
    nativeBuildInputs = [ makeBinaryWrapper ];
    passthru = { inherit python interpreter modules; };
    meta = lib.optionalAttrs (lib.length targets == 1) { mainProgram = lib.head targets; };
  }
  ''
    venv=$out/lib/venv
    mkdir -p $out/bin $venv/bin $venv/lib/${python.libPrefix}
    cat > $venv/pyvenv.cfg <<EOF
    home = ${interpreter}/bin
    include-system-site-packages = false
    version = ${interpreter.version}
    executable = ${executable}
    EOF
    ${lib.concatMapStrings (n: "ln -s ${executable} $venv/bin/${n}\n") interpreterNames}
    ln -s ${site}/${python.sitePackages} $venv/${python.sitePackages}

    ${entryPoints} ${./entry-points.py} $venv/${python.sitePackages} $venv/bin $venv/bin/python

    ${lib.concatStrings (lib.mapAttrsToList expose exposed)}
  ''
