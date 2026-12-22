# npm function

`pydd.node.npm` returns an ordinary derivation of the project, with
`override` over these arguments and with `overrideAttrs`. Beside it, `shell`
is a development shell with Node and the tools of every package, and
`planner`, `dynamic` and `closure` are as for [Python](python.md).

```{nix-arguments} ../../lib/node/default.nix
:of: npm
```

## `package.json`

Under `"pydd"`:

| Key | Value |
| --- | --- |
| `buildTools` | an object of package to a list of nixpkgs attributes; as `buildTools` |
| `overrides.<package>.env` | variables of the package's install script; as `overrides` |
| `installScripts` | a list of packages whose install scripts run; as `installScripts` |
