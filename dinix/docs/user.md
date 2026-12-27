# Run services as your own user

`config.userWrapper` runs dinit without root, for the services of a project or
of a session.

```console
$ nix build --file services.nix config.userWrapper
$ ./result/bin/dinit --user
```

dinit starts the services with `dinix.critical` set to `true` or `false`, and what they
depend on. [Start a service](services.md#start-a-service) has the rule.

Do not set `run-as` on a service: dinit cannot change the user without root. A
configuration that also runs as root reads the option `privileged`, which changes
nothing by itself:

```nix
privileged = false;
services.db.run-as = lib.mkIf config.privileged "nobody";
```

## Choose where services keep their data

A ported service writes under a state directory that dinit reads from its
environment when it starts. The Nix store path stays the same for every
directory:

```console
$ DINIX_STATE_DIR=$PWD/state ./result/bin/dinit --user
```

## Control the services

```console
$ ./result/bin/dinitctl --user list
$ ./result/bin/dinitctl --user restart web
$ ./result/bin/dinitctl --user catlog web
```

`catlog` shows the log of a service with `dinix.log = "buffer"`.

(change-a-service-while-the-others-run)=
## Change a service while the others run

`config.tuiWrapper` looks for services in a directory of the project before it
reads the store. A program can point that directory at a new build, and dinit
then reads the new description with no restart. The terminal interface of the
[examples](examples.md) works in this way. It also starts and stops each service:

```{recording} recordings/services.cast
:poster: 19

The key `l` shows the log of `database`, and `x` stops it. `migrate` depends on it and
stops too, but `worker` goes on. The key `s` on `migrate` starts `database` first.
```

## In a virtual machine

`config.systemWrapper` is dinit as the init of a virtual machine. The guest kind
`dinix` of [vivarium](https://nixidae.org/vivarium/) boots one.
