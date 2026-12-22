# Define the tasks of a project

A project has commands that people run: format, lint, deploy. Put them in
`tasks.nix`, and each one brings its own tools. Nobody installs anything first.

```{literalinclude} tasks/tasks.nix
:language: nix
```

A task is a package with one program. An attribute set makes a group.

List them:

```console
$ pynix task
{
  "fmt": "Format the Nix files",
  "lint.nix": "Look for mistakes in the Nix files"
}
```

Run one. Everything after the name goes to the task:

```console
$ pynix task fmt --check
$ pynix task lint.nix
```

- pynix looks for `tasks.nix` in the current directory, then in each parent up to
  the root of the repository.
- The task runs in the directory where you are, not where `tasks.nix` is.
- The file may be a function. pynix calls it with the defaults of its arguments.
- Options of pynix go before the name: `pynix task --print-build-logs fmt`.
- The exit status of the task is the exit status of `pynix`.
