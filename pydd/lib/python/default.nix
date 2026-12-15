{ pkgs, pydd }:
{
  /**
    The venv every Python planner of this pydd instance runs in: `packaging`,
    `pydd.python`, and the one mode that turns a plan into derivations
    (`pydd.modes`). None of it reaches an environment that comes out.

    Bound here, once for the instance, and not in `./planner.nix`: Nix does
    not memoise a call, so a venv made there was made again for every
    environment (nixidae/nixidae#1553).
  */
  plannerVenv =
    let
      scriptDir = ../../src/pydd/python/scripts;
    in
    pydd.venv {
      pythonPath = [ pkgs.python3Packages.packaging ];
      modules = [
        (pkgs.lib.fileset.difference (pkgs.lib.fileset.fileFilter (
          file: file.hasExt "py"
        ) ../../src/pydd/python) scriptDir)
        # `_hook.py` makes the backend's venv with it.
        (scriptDir + "/make-venv.py")
        ../../src/pydd/modes/__init__.py
        {
          nix = ../../src/pydd/modes/evaluate;
          nix-cli = ../../src/pydd/modes/nix_cli;
          python = ../../src/pydd/modes/render;
        }
        .${pydd.render}
      ]
      ++ pkgs.lib.optional (pydd.protocol == "out") ../../src/pydd/modes/out;
    };

  /**
    A Python environment from a uv project, planned at build time.

    Takes the arguments of `./uv.nix`; `project` is the directory that holds
    `pyproject.toml` and `uv.lock`. Returns an ordinary derivation of the
    environment, or of the application, with `override` over these arguments.
    Its `passthru` holds `planner`, `dynamic` (the output that the planner
    submits), `closure`, `env`, `app`, `shell`, `environment` and `lockCheck`.
  */
  uv = pkgs.lib.makeOverridable (args: import ./uv.nix ({ inherit pkgs pydd; } // args));

  /**
    A Python environment from a Poetry project, planned at build time.

    Takes the arguments of `./poetry.nix`; `project` is the directory that
    holds `pyproject.toml` and `poetry.lock`, at lock version 2.1 or later.
    Returns an ordinary derivation, as `uv` does, with `planner`, `dynamic`,
    `closure` and `env` in its `passthru`.
  */
  poetry = pkgs.lib.makeOverridable (args: import ./poetry.nix ({ inherit pkgs pydd; } // args));

  /**
    A Python environment from a PEP 751 lock file, planned at build time.

    Takes the arguments of `./pylock.nix`; `project` is the directory that
    holds `pylock.toml`. Reading the file needs the experimental feature
    `parse-toml-timestamps`. Returns an ordinary derivation, as `uv` does, with
    `planner`, `dynamic`, `closure` and `env` in its `passthru`.
  */
  pylock = pkgs.lib.makeOverridable (args: import ./pylock.nix ({ inherit pkgs pydd; } // args));

  /**
    A PEP 723 script, with the environment its `# /// script` block declares.

    Takes the arguments of `./script.nix`; `script` is the path of the script,
    and `<script>.lock`, which `uv lock --script` writes, pins it. Returns the
    environment with the script as `bin/<name>`, and `meta.mainProgram` set.
  */
  script = pkgs.lib.makeOverridable (args: import ./script.nix ({ inherit pkgs pydd; } // args));
}
