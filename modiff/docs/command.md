# The command

```{argparse} modiff.cli:build_parser
:prog: modiff
```

## Another Nix

modiff evaluates in its own process, with the Nix that it is built on. The `lane`
argument of `default.nix` selects one of the Nix versions that
[huggorm](https://nixidae.org/huggorm/) builds. Determinate Nix evaluates a large
configuration faster:

```sh
nix run --file https://github.com/nixidae/modiff/archive/main.tar.gz \
  --argstr lane determinate packages.default
```
