# A release build of one application in a pyproject.nix package set.
#
# Not a package with an entry point, but a venv plus a thin symlink tree over
# it: `mkApplication` takes the shape of the package's own `$out` and links the
# corresponding paths out of the venv, skipping site-packages. So
# `$out/bin/<name>` is a real venv entry point that runs standalone -- which is
# also what makes generating completions possible at all.
#
# Under nixpkgs' builders completions were generated in the package's own
# `postInstall`, by running `$out/bin/<name>`. A pyproject.nix builders package
# propagates nothing, so its entry point is not runnable during its own build.
# Generating out here, against the finished application, is both the only way
# and the more honest one: it exercises the thing users get.
{
  lib,
  runCommand,
  symlinkJoin,
  installShellFiles,
  makeWrapper,
  patchelf,
  cacert,
  pyprojectUtil,
}:

/**
  A program to install: the commands of one package of a set, in place of a
  whole venv.

  The result holds the package's `bin/` and whatever else the package installs
  outside `site-packages`. Each command runs in a venv of its own.
  `passthru.venv` is that venv.

  # Inputs

  `name`
  : The project's name in `pythonSet`

  `pythonSet`
  : The package set, from `ps.mkPythonSet`

  `program`
  : The command that the wrapper and the completions name (default: `name`)

  `package`
  : The package whose files the result links (default `pythonSet.${name}`)

  `completions`
  : `true` installs completions for bash, zsh and fish, for a program that
    answers through argcomplete (default `false`)

  `extraPaths`
  : Store paths to join into the result, such as manual pages (default `[ ]`)

  `skill`
  : Directory of one agent skill, with its `SKILL.md`. It lands at
    `share/skills/<name>/<directory name>` (default `null`).

  `pathInputs`
  : Packages for the program's `PATH`, for tools that it runs (default `[ ]`)

  `caBundle`
  : `true` gives the program a default CA bundle where `SSL_CERT_FILE` names no
    readable file (default `false`). A program that starts OpenSSL needs this in
    a Nix build.

  `malloc`
  : A package whose library replaces libc's `malloc` in the program, such as
    `pkgs.mimalloc` (default `null`: libc's). The programs it starts keep
    their own. Linux only.

  `venvPostFixup`
  : Shell text that ends the build of the program's venv, `$out`. The program
    runs there already (default `""`).

  # Example

  ```nix
  mkApp {
    name = "hello";
    inherit pythonSet;
    pathInputs = [ pkgs.git ];
  }
  ```
*/
{
  name,
  program ? name,
  # Both the set and the package: `mkApplication` takes the content from a
  # venv and the shape from the package.
  pythonSet,
  package ? pythonSet.${name},
  completions ? false,
  extraPaths ? [ ],
  skill ? null,
  pathInputs ? [ ],
  # `ekn-sandbox` in easykubenix is the gate over a program that needs it.
  caBundle ? false,
  malloc ? null,
  venvPostFixup ? "",
}:

let
  plainVenv = pythonSet.mkVirtualEnv "${name}-env" { ${name} = [ ]; };

  # The venv's `bin/python3.X` starts the real interpreter. This puts a copy of
  # that interpreter in its place, with the allocator as its first library, so
  # that its `malloc` comes before libc's. Not `LD_PRELOAD`: every program that
  # the application starts would inherit it.
  venv =
    if malloc == null && venvPostFixup == "" then
      plainVenv
    else
      plainVenv.overrideAttrs (old: {
        nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ lib.optional (malloc != null) patchelf;
        postFixup =
          (old.postFixup or "") + lib.optionalString (malloc != null) replaceMalloc + venvPostFixup;
      });
  replaceMalloc = ''
    rm "$out/bin/${python.executable}"
    cp ${python}/bin/${python.executable} "$out/bin/${python.executable}"
    chmod u+w "$out/bin/${python.executable}"
    patchelf --add-needed ${mallocLibrary} "$out/bin/${python.executable}"
    chmod u-w "$out/bin/${python.executable}"
  '';
  inherit (pythonSet) python;
  mallocLibrary = "${lib.getLib malloc}/lib/lib${lib.getName malloc}.so";

  app = pyprojectUtil.mkApplication { inherit venv package; };

  # **Rendered by argcomplete, from the name of the program.** The script is
  # the same for every argcomplete program: it exports the variables the
  # protocol names and calls the program back on file descriptor 8. Nothing is
  # read out of the command tree, so nothing here has to import the program.
  #
  # The venv's own interpreter runs it, because that is where argcomplete is.
  generatedCompletions =
    runCommand "${name}-completions"
      {
        nativeBuildInputs = [
          installShellFiles
        ];
      }
      ''
        ${venv}/bin/python ${./render-completions.py} ${program} "$PWD/rendered"
        installShellCompletion --cmd ${program} \
          --bash rendered/bash \
          --zsh rendered/zsh \
          --fish rendered/fish
      '';

  installedSkill = runCommand "${name}-skill" { } ''
    mkdir -p $out/share/skills/${name}
    cp -r ${skill} $out/share/skills/${name}/${baseNameOf skill}
  '';

  # **`--set-default SSL_CERT_FILE` does not work here, and the reason is the
  # whole difficulty.** A Nix build sandbox does not leave the variable unset.
  # It sets both `SSL_CERT_FILE` and `NIX_SSL_CERT_FILE` to
  # `/no-cert-file.crt`, a path that deliberately does not exist -- measured,
  # by reading `env` out of a plain `runCommand`. So the variable is always
  # set, `--set-default` never fires, and the program still starts with no
  # trust store.
  #
  # The condition that is true in a sandbox and false everywhere else is
  # therefore "the inherited `SSL_CERT_FILE` names nothing readable", which is
  # what this tests. A caller with a real trust store, including a private CA,
  # keeps it. `NIX_SSL_CERT_FILE` is left alone: it is Nix's own variable, and
  # nothing in a sandbox can reach the network for it to matter.
  caBundleRun = ''
    if [ ! -r "''${SSL_CERT_FILE:-}" ]; then export SSL_CERT_FILE="${cacert}/etc/ssl/certs/ca-bundle.crt"; fi
  '';

  # Two independent reasons to wrap, so they compose in one wrapper rather
  # than each claiming the only one.
  wrapperArgs =
    lib.optionals caBundle [
      "--run"
      caBundleRun
    ]
    ++ lib.optionals (pathInputs != [ ]) [
      "--prefix"
      "PATH"
      ":"
      (lib.makeBinPath pathInputs)
    ];

  # The wrapper replaces one file of the application and keeps the rest: a
  # completion script, a manual page, an icon.
  #
  # `symlinkJoin` over the application, with `makeWrapper` replacing the one
  # entry point, keeps every other path. `rm` first, because the join already
  # linked the unwrapped program to that name.
  wrapped =
    if wrapperArgs == [ ] then
      app
    else
      symlinkJoin {
        name = "${name}-wrapped";
        paths = [ app ];
        nativeBuildInputs = [ makeWrapper ];
        postBuild = ''
          rm "$out/bin/${program}"
          makeWrapper "${app}/bin/${program}" "$out/bin/${program}" ${lib.escapeShellArgs wrapperArgs}
        '';
      };
in
symlinkJoin {
  inherit name;
  paths = [
    wrapped
  ]
  ++ lib.optional completions generatedCompletions
  ++ lib.optional (skill != null) installedSkill
  ++ extraPaths;
  inherit (package) meta;
  passthru = package.passthru // {
    inherit venv package;
    inherit (package) version;
  };
}
