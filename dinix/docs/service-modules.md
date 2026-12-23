# Ported services

Each file in `services/` is a service module, which one entry in
`system.services` uses ([](services.md) shows how). An option of this page goes
inside that entry. Every entry also takes the `dinit` options, such as
`dinit.service.dinix.critical`, which [](options.md) lists.

Every module but OpenSSH runs in four tests: as root and as a user, in a
container and in a virtual machine. OpenSSH has a test of its own, in a container
as root and as a user.

## Caddy

The state directory arrives as `XDG_DATA_HOME` and `XDG_CONFIG_HOME`, so `env` carries it.

```{nix-options}
:source: services
:prefixes: caddy.
```

## Garage

The data directories are not a flag and not an environment override, so the TOML is written at startup, and a scripted sub-service applies the cluster layout once. One of the rare ports whose image carries a shell.

```{nix-options}
:source: services
:prefixes: garage.
```

## Kubernetes control plane

The control plane is ordinary unprivileged userland — no cgroup, no container — so it needs no root; a node that runs pods does, so kwok answers for the nodes instead. The certificates and the kubeconfig cannot live in a store path, so a scripted sub-service writes them with openssl, which makes this a second shell port. etcd refuses to start unless `--initial-cluster` agrees with `--initial-advertise-peer-urls`.

```{nix-options}
:source: services
:prefixes: kubernetes.
```

## MailHog

No configuration file and nothing on disk. The binary is `MailHog`, which is not the package name. Its v1 API answers with a bare array rather than an object, so a check reads the status code and not a field.

```{nix-options}
:source: services
:prefixes: mailhog.
```

## Mailpit

No configuration file at all. `--database` is not optional in practice: without it mailpit writes a temporary file under `$TMPDIR`.

```{nix-options}
:source: services
:prefixes: mailpit.
```

## Meilisearch

The port sets everything through `MEILI_*` variables, the database path among them, so `env` carries them.

```{nix-options}
:source: services
:prefixes: meilisearch.
```

## Memcached

`services/memcached.nix` runs a memcached server. The options are
services-flake's, option for option: `package`, `bind`, `port`, `startArgs`.

```nix
system.services.memcached-main.imports = [ memcachedService ];
```

memcached keeps no data on disk, so unlike redis it asks for no directory and
has no `dataDir` — the services-flake module leaves its own unused.

**memcached refuses to run as root, and the container runs as root.** Set
`dinit.service.run-as = "nobody"` — dinit changes user before exec, so the
server never sees root and needs no `-u`. `nobody` is in the user database
dinix writes, and dinit resolves the name against the passwd and group files
the container mounts a file at a time. Where dinit is not root, memcached's own
`-u` does it instead, as `startArgs`.

```{nix-options}
:source: services
:prefixes: memcached.
```

## MongoDB

`mongodb-ce` is unfree, so the package set needs `config.allowUnfree`. The storage path is a command-line flag, so there is no config file. Its Unix socket defaults to `/tmp`, which an unprivileged container user cannot write, so it is pointed under the state directory.

```{nix-options}
:source: services
:prefixes: mongodb.
```

## Mosquitto

`persistence_location` exists only in the configuration file, so a persistent broker gets its path as `working-dir`. `user root` stops it dropping to `nobody` and losing the ability to write.

```{nix-options}
:source: services
:prefixes: mosquitto.
```

## MySQL (MariaDB)

MariaDB. `mariadbd --user=root` is the one value that works whether or not the service manager is root. Databases and accounts arrive through `--init-file`, so they run at every start and must be idempotent.

```{nix-options}
:source: services
:prefixes: mysql.
```

## NATS

The whole configuration is one JSON file, because `nats-server -c` on an empty one exits 1. Only the JetStream store directory is an argument, as `-sd`.

```{nix-options}
:source: services
:prefixes: nats.
```

## nginx

The document root is `nginx.root`, and the state directory is an argument.

```{nix-options}
:source: services
:prefixes: nginx.
```

## OpenSSH

[](openssh.md) explains the host keys, the user and the shell that it needs.

```{nix-options}
:source: services
:prefixes: openssh.
```

## PHP-FPM

nixpkgs has a module of its own, `pkgs.php.services.default`, which also works in
dinix. This one adds a `php.ini` of your own and a socket under the state
directory.

```{nix-options}
:source: services
:prefixes: phpfpm.
```

## PostgreSQL

`services/postgres.nix` runs a cluster, with the options services-flake gives
it:

```nix
system.services.postgres-main = {
  imports = [ postgresService ];
  postgres.port = 5432;
  postgres.settings.log_connections = true;
};
```

Two services: `initdb` is a sub-service, rendered as
`postgres-main-init`, and the server depends on it.

**Settings go on the command line, not into a `postgresql.conf`.** Each one
becomes a `-c name=value` argument, so nothing is written into `PGDATA` at
startup — which is what services-flake needs a shell for — and the state
directory reaches postgres through the substitution dinit already does.
`unix_socket_directories` is therefore not settable through `settings`; use
`socketDir`.

**`dataDir` is the instance directory, and `PGDATA` is `${dataDir}/data`.**
services-flake uses `dataDir` as `PGDATA` directly, which cannot work here:
`initdb` refuses a directory that is not empty, and the socket directory has
to live on the same volume.

`initdb` runs under [`dinix-unless`](porting.md), which execs it only while
`PG_VERSION` is absent — so the dependency stays a real one and a first run
that genuinely fails still stops the server.

`term-signal = INT` is postgres's fast shutdown: it rolls back and disconnects
rather than waiting for clients to leave. Without it a container waits out its
grace period whenever anything is connected.

**postgres refuses to run as root**, and so does `initdb`. Where dinit is
root, give the service and its sub-service `dinit.service.run-as` and own the
directories to that account; the collection in
`tests/collections/postgres.nix` shows the shape.

**A postgres image needs `/bin/sh`**, which no other dinix service does.
`initdb` runs `"<bindir>/postgres" -V` through `popen` to check the server it
is about to initialise, and `popen` is glibc running `/bin/sh -c`. Without one
it fails with `could not execute command … No such file or directory`, which
names postgres rather than the shell and sends the reader looking in the wrong
place. busybox is enough.

Not ported yet: `createDatabase`, `initialDatabases` and `initialScript`. All
three run SQL through `psql` after the server is up, which is a second
question — see [nixidae/nixidae#1434](https://github.com/nixidae/nixidae/issues/1434).

```{nix-options}
:source: services
:prefixes: postgres.
```

## Prometheus

The configuration file is JSON, which Prometheus reads because JSON is YAML.

```{nix-options}
:source: services
:prefixes: prometheus.
```

## Redis

`services/redis.nix` runs a redis server. The options are
[services-flake](https://github.com/juspay/services-flake)'s, option for
option, and an instance is one `system.services` entry:

```nix
system.services.redis-main.imports = [ redisService ];
system.services.redis-cache = {
  imports = [ redisService ];
  redis.port = 6380;
};
```

Each entry becomes a dinit service of the same name, and its `dataDir` becomes
a `dirs` entry. No shell: services-flake wraps redis in a start script to make
that directory, and dinix has already made it before any service starts.

```{nix-options}
:source: services
:prefixes: redis.
```
