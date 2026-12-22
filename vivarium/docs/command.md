# The `vivarium` command

`packages.vivarium` holds it. `ATTR` is an attribute of `--file`, the
`default.nix` of the current directory unless given.
[Exit statuses](run-output.md#exit-statuses) says what each one means.

The runner in a test's `.driver` is another program, `vivarium-runner`. It
takes the options of `vivarium run` after `--`, and has `ctl`, `monitor` and
`logs` as this one does.

```{argparse} vivarium_eval.cli:parser
:prog: vivarium
```
