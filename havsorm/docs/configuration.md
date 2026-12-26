# Configuration

The minion or master configuration takes these keys. The values are the defaults,
apart from `warm` and `nix_settings`, which are not set:

```yaml
havsorm:
  eval_store: dummy://
  warm: false
  store: auto
  nix_settings:
    substituters: https://cache.nixos.org
```

`eval_store`
: The store that an evaluation uses. `dummy://` holds nothing and takes nothing, so
  a file that makes a derivation or copies a path fails. `ext_pillar: nix` does not
  read this key: it takes [its own `store`](pillar.md).

`warm`
: `true` keeps the evaluator, and what it evaluated, in every process that
  renders `#!nix` or reads the Nix pillar. On a master those are the workers that
  compile pillar. A minion runs each job in its own process, so it gains
  nothing. `false` makes a new evaluator for each render. With no value, only the
  reactor is warm.

`store`
: The store that the states change.

`nix_settings`
: Settings of nix.conf for the states and functions that open `store`. A render, a
  pillar and `havsorm.eval` do not apply them. A value may be a YAML boolean or a list.
