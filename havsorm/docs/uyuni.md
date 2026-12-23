# Use havsorm with Uyuni

A client of Uyuni or SUSE Multi-Linux Manager renders its states in the Salt
bundle, `venv-salt-minion`: Salt 3006.0 on Python 3.11. havsorm works in it.

## Install havsorm into the bundle

The bundle takes Python packages with Salt's `pip.install`. havsorm and huggorm
are not on PyPI yet, so pip needs their wheels as files. `checks.bundle` in
[`default.nix`](https://github.com/nixidae/havsorm/blob/main/default.nix) builds
both wheels, installs them into the bundle with no network, and renders states
and pillar with the bundle's own `salt-call`. Its download of the bundle fails now:
the repository no longer holds that build
([the defect](https://github.com/nixidae/nixidae/issues/1117)).

## Use it

A formula or a state channel can hold `#!nix` SLS files, and the `.nix` files
that they import.

`formulas/` holds `nix-host`, a formula in Uyuni's layout. Copy
`formulas/metadata/nix-host` to `/srv/formula_metadata/nix-host`, and
`formulas/states/nix-host` to `/srv/salt/nix-host`. Its form asks for a Nix
version, the experimental features, a profile and a limit for free space. Its
state installs Nix, sets the profile and collects garbage.
