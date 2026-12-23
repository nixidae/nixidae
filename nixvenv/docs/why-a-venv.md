# Why a venv

nixpkgs has two ways to give packages to Python. Each works for the interpreter,
and each has a case where another program gets a different answer.

## `PYTHONPATH`

A build and `nix-shell` put each Python package of `packages` on `PYTHONPATH`.
The variable is for every process, not for one interpreter:

- A Python of another version reads it too, and imports packages that were not
  built for it.
- `python -I` and `python -E` ignore it. A tool that starts Python that way,
  to be safe from the environment, finds no packages.
- A tool that reads the variable itself gives it its own meaning. zuban took
  the `typing_extensions.py` there for its own stub of that module
  (nixidae/nixidae#1046).

## `python.withPackages`

`withPackages` sets no `PYTHONPATH`, and a subprocess of `sys.executable` sees
the same packages. It differs from a venv in three ways:

- `sys.prefix` and `sys.base_prefix` are equal. Python defines a venv as the
  case where they differ, so a tool that looks for one finds none.
- It keeps importable modules only. An application in the list is left out with
  everything that it needs, and there is no message.
- It cannot import from a working tree.

## What nixvenv makes

nixvenv makes what `python -m venv` makes: a `pyvenv.cfg`, a `bin/` and a
`site-packages`. Python finds `pyvenv.cfg` beside the executable and does the
rest, so nixvenv needs no variable and no patch to the interpreter.

It stops on a package that was built for another interpreter. `withPackages`
leaves such a package out.
