# Configuration

The minion or master configuration takes these keys. `eval_store` and `store` show their
defaults. `warm` and `nix_settings` have none, and show an example:

```yaml
havsorm:
  eval_store: dummy://
  warm: true
  store: auto
  nix_settings:
    substituters: https://cache.nixos.org
```

`eval_store`
: The store that an evaluation uses. `dummy://` holds nothing and takes nothing, so
  a file that makes a derivation or copies a path fails. `ext_pillar: nix` does not
  read this key: it takes [its own `store`](pillar.md).

`warm`
: `true` keeps the evaluator, and what it evaluated, until the process ends that
  renders `#!nix` or reads the Nix pillar. How much that saves depends on the process:

  - On a minion, each job is a process. All `#!nix` files of one highstate share the
    evaluator. Nothing is left for the next highstate.
  - On a master, the workers that compile pillar go on, so every later pillar is faster.

  `false` makes a new evaluator for each file. With no value, only the reactor is warm.

`store`
: The store that the states change.

`nix_settings`
: Settings of nix.conf for the states and functions that open `store`. A render, a
  pillar and `havsorm.eval` do not apply them. A value may be a YAML boolean or a list.
