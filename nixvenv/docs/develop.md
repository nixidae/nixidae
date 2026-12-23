# Develop without rebuilding

An editable venv imports your source from where it is. An edit reaches the next
import, and Nix builds nothing.

## A project with a pyproject.toml

Use `ps.mkEditableProject` in place of `ps.mkProject`. The `dev` output of
[the example](package.md) does this:

```console
$ nix build --file . dev
$ ./result/bin/python -c 'import hello; print(hello.__file__)'
/home/me/hello/src/hello/__init__.py
```

`root` is the directory of the project as a string, `toString ./.`. A path
without `toString` gets copied to the store, and the copy never changes.

Add the venv to a shell to have its commands on `PATH`:

```nix
pkgs.mkShell { packages = [ dev ]; }
```

Build it again when `pyproject.toml` changes: the dependencies and the commands
come from there.

## Source directories without a pyproject.toml

`nixvenv` takes `editable`, a list of directories to import from:

```nix
nixvenv {
  python = pkgs.python3;
  packages = ps: [ ps.httpx ];
  editable = [ (toString ./src) ];
}
```
