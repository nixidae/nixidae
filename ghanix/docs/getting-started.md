# Getting started

`lib.evalWorkflow` takes a workflow as Nix and returns it as a value.
`lib.toYamlScript` writes that value as YAML.

## Write a workflow

Put this in `ci.nix`:

```{literalinclude} getting-started/ci.nix
:language: nix
```

`ghanix.checkout` and `ghanix.nix.install` add the checkout and the Nix
installation as the first steps of the job. A step that makes room on the
disk comes between them, because `ghanix.freeDiskSpace` is on by default.

## Render it

```console
$ nix build --file ci.nix
$ install -D -m 644 result .github/workflows/build.yml
```

A key that the workflow level does not know is an evaluation error. A job
and a step accept any key, so GitHub can add keys without a change here.

[](render.md) writes the files for a repository and checks them.
[](job-steps.md) explains the steps that a job asks for by name.
[Workflow options](options.md) lists every option of the schema.
