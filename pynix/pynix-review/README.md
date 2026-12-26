# pynix-review

What a nixpkgs change rebuilds, in what order, and how long Hydra took to
build it. A library and a CLI for review bots, built on
[huggorm](https://github.com/nixidae/huggorm).

pynix-review evaluates the same attributes in two nixpkgs trees. Each tree
gets its own evaluator over an in-memory store, so no `.drv` file reaches
disk. It diffs the two derivation closures and layers the changed set by
depth, two ways:

- longest path: depth 1 has no changed input, and building depth k or less
  builds exactly what it selects;
- nearest: the distance from what the change touched, which is what
  "direct dependents" means. A depth here can need more builds than it
  selects.

A fixed-output derivation matches by its content address, so a fetch whose
`.drv` moved but whose output did not counts as unchanged.

## Use it

Review a pull request of nixpkgs: find what it rebuilds, build that within an hour, and
write a report. GitHub gives the list of rebuilds only to a token.

```console
$ export GITHUB_TOKEN=...
$ nix build --file https://github.com/nixidae/pynix/archive/main.tar.gz packages.pynix-review
$ ./result/bin/pynix-review pr 584702 --out ./review
```

`./review/built/built.md` is the report, as a GitHub comment. `pr` builds nothing when the
change rebuilds more than 1000 derivations (`--max-derivations`).

| Command | Does |
| --- | --- |
| `diff --before TREE --after TREE --attrs FILE` | Prints what changed between two trees, as `bundle.json`. A tree is a directory or a tarball URL. `--build-times` adds the times of Hydra. |
| `plan bundle.json` | Prints what fits in `--budget` seconds of build time, 3600 by default. |
| `build bundle.json --out DIR` | Builds in that order for `--wall` seconds, 3600 by default, and writes the result of each derivation. A build that fails is a result: the exit status is 0. |
| `pr NUMBER --out DIR` | Runs `diff` and `build` for a pull request on GitHub. |

pynix-review is part of [nixidae](https://github.com/nixidae/nixidae). Work
happens there.
