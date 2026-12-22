# Install packages, profiles and units from the Nix store

A minion takes what a builder made. The states below substitute store paths and
never build, so the minion needs a binary cache that holds them. Each state
reports what it changed. `test=True` changes nothing, with one exception:
`havsorm.store_present` creates an empty store where there is none
([the defect](https://github.com/nixidae/nixidae/issues/2065)).

## Install Nix

Nix itself, with no installer script and no distribution package:

```yaml
nix:
  havsorm.store_present:
    - version: 2.34.6
    - settings:
        experimental-features: nix-command flakes
        build-users-group: nixbld
```

The minion reads Nix's release `fallback-paths.nix` for its system,
opens the store (which creates `/nix`), substitutes Nix's closure,
points `/nix/var/nix/profiles/default` at it, writes `nix.conf`, and
links `nix-daemon.socket` and `nix-daemon.service` from Nix's own
units. Without `version` it installs the Nix that havsorm links. Write a
boolean setting as a string, such as `"true"`. Build
users are Salt's `group.present` and `user.present`.

## Keep a store path

`havsorm.realised` substitutes a store path that the store does not hold, and
roots it so that the collector keeps it:

```yaml
hello:
  havsorm.realised:
    - name: /nix/store/...-hello-2.12.1
    - root: /nix/var/nix/gcroots/salt/hello
```

## Use a profile with generations

A profile points at a store path through numbered generations, as Nix
keeps them:

```yaml
salt-env:
  havsorm.profile:
    - name: /nix/var/nix/profiles/salt
    - path: /nix/store/...-salt-env

salt-env-history:
  havsorm.generations_deleted:
    - name: /nix/var/nix/profiles/salt
    - older_than: 30d
```

`havsorm.profile` substitutes the path if needed and makes a new
generation only on a change, so the old one stays for a rollback.
`havsorm.generations_deleted` deletes the generations but the current
one, or those older than `older_than`, by Nix's own rules.

## Run a systemd unit

A systemd unit from the store, restarted the way Salt restarts any
service whose unit file changed:

```yaml
nginx-unit:
  havsorm.unit:
    - name: nginx.service
    - path: /nix/store/...-unit-nginx.service/nginx.service
nginx:
  service.running:
    - watch:
      - havsorm: nginx-unit
```

`havsorm.unit` substitutes the store path that holds the unit, roots it
at `/nix/var/nix/gcroots/salt/<name>` so the collector keeps the
service's closure, links the unit into `/etc/systemd/system`, and
reloads systemd when the link changed. It replaces a symbolic link of that
name, and never a unit file.

## Collect garbage

Garbage collection, as a condition:

```yaml
nix-store:
  havsorm.garbage_collected:
    - keep_free: 10G
```

With `keep_free`, it collects only when the store's file system has
less free than that. It deletes only what no root reaches, so
profiles, units and realised paths survive. `test=True` lists the dead
paths through Nix's own `--print-dead` answer.
