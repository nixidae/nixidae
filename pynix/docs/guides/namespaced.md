# Build without a change to the store

`pynix build --namespaced` builds in a store that exists for this build only. It
reads everything in your store, and writes nothing to it. No daemon takes part, and
you do not need root. It works on Linux.

Use it to:

- try a build with sandbox settings that the daemon does not let you change;
- give a build a directory of your machine, such as a compiler cache;
- keep test builds out of a store that you do not want to fill.

```console
$ pynix build --file ./package.nix --namespaced
```

The output is gone when the command ends. Three options change that:

| option | the result |
| --- | --- |
| `--copy-back` | goes into your store if the build succeeds |
| `--overlay-dir DIR` | stays in `DIR`, and the next build with the same `DIR` finds it |
| `--copy URI` | goes to another store |

A directory of your machine in the sandbox, as `/inside=/outside`:

```console
$ pynix build --file ./package.nix --namespaced --copy-back \
    --sandbox-path /ccache=$HOME/.cache/ccache
```

Such a build can depend on what is in that directory. Do not share its output.

## When it cannot read the signing key

On a machine with `secret-key-files` in `nix.conf`, the build ends with
`opening file ... Permission denied` (nixidae/nixidae#1957). Turn the signature off
for this command:

```console
$ NIX_CONFIG="secret-key-files =" pynix build --file ./package.nix --namespaced
```
