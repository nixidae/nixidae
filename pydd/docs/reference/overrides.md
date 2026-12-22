# Package overrides

The keys of `[tool.pydd.overrides.<package>]` in `pyproject.toml`, and of
`overrides.<package>` in Nix. The name in parentheses is the one in Nix. An
unknown key fails the evaluation.

```{nix-arguments} ../../lib/python/overrides.nix
:of: keys
:value: in Nix
```

A package that installs from a wheel takes `patches`, `post-install`,
`dependencies` and `artifact`. The other keys change a build from source.
[Change one package](../guides/change-a-package.md) has examples.
