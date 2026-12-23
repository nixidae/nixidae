# Render the workflows, and check for drift

GitHub reads `.github/workflows/*.yml` from the commit, so the rendered files
are in the repository. This file writes them, and has a check that fails when
someone edits a file by hand or forgets to render.

Put this in `workflows.nix` at the root of the repository:

```{literalinclude} render/workflows.nix
:language: nix
```

Write the files, and commit them:

```console
$ nix run --file workflows.nix update
$ git add .github/workflows
```

Run the check in CI, or with your other checks:

```console
$ nix build --file workflows.nix check
```

`lib.toYamlScript` is a Python script that needs PyYAML. It writes a string of
more than one line as a literal block, so a `run:` body is readable in a diff.
It quotes the key `on`, because YAML 1.1 reads a bare `on` as `true`.

YAML is a superset of JSON. A file that holds `builtins.toJSON workflow` is
also a valid workflow and needs no script, but nobody can review it.
