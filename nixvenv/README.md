# nixvenv

A real Python venv from nixpkgs packages. `sys.prefix` and `sys.executable`
are the venv, a subprocess of `sys.executable` sees the same packages, and
no PYTHONPATH is set. Every tool that asks Python where its packages are
gets the same answer as the interpreter.

```nix
{ pkgs ? import <nixpkgs> { } }:
let
  inherit ((import (builtins.fetchTarball "https://github.com/nixidae/nixvenv/archive/main.tar.gz") {
    inherit pkgs;
  }).lib) nixvenv;
in
nixvenv {
  python = pkgs.python3;
  packages = ps: [ ps.httpx ps.pytest ];
  executables = [ "python" "pytest" ];
}
```

It also builds projects that have a `pyproject.toml`, with every dependency
from nixpkgs, and turns one into a program to install.

The documentation is at [nixidae.org/nixvenv](https://nixidae.org/nixvenv/).

Developed in [nixidae](https://github.com/nixidae/nixidae); this repository
is an export of its `nixvenv/` directory.
