# Configuration

The minion or master configuration takes these keys. The values are the defaults,
apart from `nix_settings`, which is empty:

```yaml
havsorm:
  eval_store: dummy://
  warm: false
  store: auto
  nix_settings:
    substituters: https://cache.nixos.org
```

`eval_store`
: The store that an evaluation uses. `dummy://` holds nothing, so a file that
  reads a derivation or copies a path fails.

`warm`
: `true` keeps the evaluator, and what it evaluated, in every process that
  renders `#!nix` or reads the Nix pillar. On a master those are the workers that
  compile pillar. A minion runs each job in its own process, so it gains
  nothing. The reactor is always warm. Every other render makes a new evaluator.

`store`
: The store that the states change.

`nix_settings`
: Settings of nix.conf for the process of the job.
