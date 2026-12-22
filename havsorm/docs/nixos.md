# Deploy NixOS hosts

## Run Salt on NixOS

The module runs nixpkgs' `services.salt.master` and `services.salt.minion` from
`packages.saltEnv`, a Python with Salt and havsorm. This is a minion:

```{literalinclude} nixos/configuration.nix
:language: nix
```

A switch does not restart the minion, because `havsorm.system` runs inside one of
its jobs, and a restart would lose the answer of the job.

## Switch a host to a system

A NixOS host, switched to a system a builder made, as `nixos-rebuild
switch` switches it:

```yaml
web:
  havsorm.system:
    - name: /nix/store/...-nixos-system-web1-26.05
```

The minion substitutes the system's closure, makes a new generation of
`/nix/var/nix/profiles/system`, and runs `switch-to-configuration` under
`systemd-run`. `action: boot` and `action: test` work as in
`nixos-rebuild`. `test=True` runs `dry-activate`, which lists the units
the switch would restart, when the store already holds the system.

`havsorm.rolled_back` goes back one generation and activates it, for an
orchestration's `onfail`. `salt web1 havsorm.system_rollback` does the
same from the command line.

## Deploy one host at a time

This orchestration deploys one minion at a time. Each step needs the one before,
so a failure stops the rest. After a failure, every minion goes back to its
system in `good`:

```{literalinclude} ../tests/fleet/srv/orch/deploy.sls
:language: nix
```

```console
$ salt-run state.orchestrate orch.deploy \
    pillar='{systems: {web1: /nix/store/...}, good: {web1: /nix/store/...}}'
```

Do not use Salt's `batch` with `failhard` for this. Salt also reads that
`failhard` as the orchestration's own, so the run ends before the restore.

## Target hosts by their system

```console
$ salt -G 'nixos:system:/nix/store/...-nixos-system-web1-26.05' test.ping
$ salt -G 'nix:daemon:True' havsorm.collect_garbage
```

`nix` holds the Nix havsorm links (`version`, `system`), whether the host
has a store and a daemon, and the default profile's target. `nixos`
holds a NixOS host's running, booted and next-boot systems and its
version. `havsorm.system` refreshes the grains after a switch.
