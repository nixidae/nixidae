# Cargo function

`pydd.rust.cargo` returns an ordinary derivation of the project's binaries,
with `override` over these arguments and with `overrideAttrs`. The attributes
beside it: `tests` runs every test, `shell` is a development shell, and
`planner`, `dynamic` and `closure` are as for [Python](python.md).

```{nix-arguments} ../../lib/rust/default.nix
:of: cargo
```

## `Cargo.toml`

Under `[package.metadata.pydd]` or `[workspace.metadata.pydd]`:

| Key | Value |
| --- | --- |
| `build-tools` | a table of crate to a list of nixpkgs attributes; as `buildTools` |
| `overrides.<crate>.env` | variables of the crate's nodes; as `overrides` |
