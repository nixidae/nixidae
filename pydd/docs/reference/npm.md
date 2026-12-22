# npm function

`pydd.node.npm` returns an ordinary derivation of the project, with
`override` over these arguments and with `overrideAttrs`. `planner`,
`dynamic` and `closure` beside it are as for [Python](python.md).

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
