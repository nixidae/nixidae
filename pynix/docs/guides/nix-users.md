# pynix for people who know nix

`pynix` runs the same evaluator and talks to the same store as `nix`. Most
commands have the same name. This page lists what differs.

## The commands

| `nix` | `pynix` |
| --- | --- |
| `nix eval --file . a.b` | `pynix eval --file . --attr a.b` |
| `nix eval --expr E` | `pynix eval --expr E` |
| `nix eval --json ...` | the same. Without `--json` you get JSON too, with indents |
| `nix build --file . a b` | `pynix build --file . --attr a --attr b` |
| `nix build .#a` | `pynix build --flake .#a` |
| `nix build --print-out-paths ...` | the same |
| `nix run`, `nix repl` | the same, with `--flake`, or `--file` and `--attr` |
| `nix shell --file . a b`, `nix shell .#a`, `nix fmt` | the same |
| `nix develop --file . a -c CMD` | `pynix develop --file . --attr a -- CMD` |
| `nix log P`, `nix why-depends A B` | the same |
| `nix copy --to S P` | the same |
| `nix store gc`, `ls`, `cat`, `verify`, ... | `pynix store ...` |
| `nix flake`, `nix config`, `nix registry`, `nix key`, `nix hash` | the same |
| `nix search nixpkgs Q` | `pynix search --file '<nixpkgs>' Q`, which also [finds options](search.md) |

## What surprises

**An attribute needs `--attr`.** `pynix build --file . hello` is an error. Write
`--attr hello`, or `--file '.#hello'`.

**`build` makes no `result` link.** It prints the outputs as JSON. Use
`--out-link result` for the link, or `--print-out-paths` for one path on each
line. Without a link, nothing keeps the output from the garbage collector.

**The result is on standard output, and all else is on standard error.** So a pipe
to `jq` always works:

```console
$ pynix build --file '<nixpkgs>' --attr hello | jq -r .outputs.out
/nix/store/dcg4mi1h810kl0q5skk995b8nb2idg1g-hello-2.12.3
```

**A plain name reads `NIX_PATH` first.** `--file nixpkgs` is `<nixpkgs>`, and the
flake registry comes second. Start a local path with `./`.
[Name a target](../pynix/index.md) has the rules.

**A program on standard input.** `--file -` reads the expression from a pipe, in
every command that takes `--file`:

```console
$ echo '{ greeting = "hi"; }' | pynix eval --file=-#greeting
"hi"
```

## What only pynix has

- [`search`](search.md) finds options, and packages by the name of a program.
- [`build --update-fod`](hashes.md) writes the correct hash into your file.
- [`task`](tasks.md) runs the tasks of a project.
- [`build --namespaced`](namespaced.md) builds in a store of its own.
- [`sbom`](sbom.md) lists what a package contains.
- `build --nom` draws the progress as nix-output-monitor does: [](#see-what-a-build-does).
- `build --copy URI` copies the outputs to another store after the build.

(see-what-a-build-does)=
## See what a build does

`pynix build --nom` draws the builds as a tree on stderr, with the time of each one. The
result on stdout stays the same, so a pipe into `jq` works.

```{recording} ../recordings/build.cast
:poster: 20

Four builds appear as a tree. Each one gets a check mark when it ends, and then `jq`
prints the path of the output.
```
