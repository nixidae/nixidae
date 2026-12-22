# Write a planner

A planner is a derivation that decides, while Nix builds, what Nix builds
next. It writes a graph of derivations and submits the root. Use one when
only a build can know the graph: the answer is in an archive, or a tool such
as cargo gives it.

## One node for each line of a file

`default.nix` makes the planner. `menu` is any data for it. A store path in
the menu is an input of the planner, and the nodes may use it:

```{literalinclude} planner/default.nix
:language: nix
```

`plan.py` reads the file and writes the graph:

```{literalinclude} planner/plan.py
:language: python
```

With `alpha` and `beta` in `text.txt`:

```console
$ nix build --file . out
$ cat result
node alpha
node beta
```

`out` is the output of the root. It is a string, so another derivation can
use it, and `nix build` can build it. It has no `meta`, and `nix run` refuses
it. `planner` is the planner itself.

## Four rules

- **Write the leaves first.** Nix checks each input when it writes a node.
- **Name an input twice**: `output()` gives the text that the script reads,
  and `needs()` gives the entry for `drvs`.
- **The root has the `name` of `mkPlanner`.** Nix refuses another name.
- **A planner does not build.** It cannot read the output of a node that it
  wrote, or the `.drv`. Give that work to a second planner.

## Offer a package without building it

`pydd.candidate` gives the planner a derivation and builds nothing. Nix builds
it when a node uses it:

```nix
menu.compilers = {
  gcc = pydd.candidate pkgs.gcc { };
  clang = pydd.candidate pkgs.clang { };
};
```

The planner gets `{ drv, outputs }`: the path of the `.drv`, for `drvs`, and
the path of each output.

## Other ways to write the graph

| Write the graph | with | Example |
| --- | --- | --- |
| in Python | `pydd.mkPlanner` | [`examples/hello`](https://github.com/nixidae/pydd/tree/main/examples/hello) |
| in Nix, evaluated in the planner | `pydd.evaluate.mkEvaluated`, in the mode `huggorm` | [`examples/evaluated`](https://github.com/nixidae/pydd/tree/main/examples/evaluated) |
| as JSON, from any language | `pydd-drv graph` | [`examples/graph`](https://github.com/nixidae/pydd/tree/main/examples/graph) |

`pydd-drv` is a small C++ program, in `packages`. `graph` reads Nix's
derivation JSON for each node, keyed by a name that you choose. A node names
another by that key in `inputs.drvs`, and reads its output as `{{key^out}}`.
The program writes the leaves first, and submits the root.

With `lib.out`, a planner writes only its root, and every other node must
exist before:
[`examples/released`](https://github.com/nixidae/pydd/tree/main/examples/released).
[`examples/nested`](https://github.com/nixidae/pydd/tree/main/examples/nested)
has a planner that reads the graph of another.

[Library](../reference/library.md) has the arguments. [Facts](../facts.md)
gives the reason for each rule.
