# Run services in a container

dinit is a small init. `config.containerWrapper` runs it as process 1 of a
container, with your services read from the Nix store. The image needs no shell
and no writable root filesystem.

## Build an image

Put this in `image.nix`:

```{literalinclude} containers/image.nix
:language: nix
```

```console
$ nix build --file image.nix
$ podman load --input result
$ podman run --rm --publish 6379:6379 my-redis
```

The entrypoint is the wrapper, and the image tool is your choice.
[nix2container](https://github.com/nlewo/nix2container) also works, and makes no
archive.

## Say when the container stops

A container runtime restarts a container when its process 1 exits. So a service
tree has to say which services must take the container down with them.
`services.<name>.dinix.critical` says it, by how the service attaches to dinit's
`boot` service:

| value | effect |
| --- | --- |
| `true` | `boot` depends on it. It stops, every service stops, dinit exits. |
| `false` | `boot` waits for it. It can crash and restart forever. |
| `null` | No attachment. Write `services.boot.depends-on` yourself. Default. |

Do not set `smooth-recovery` on a critical service. dinit then restarts the process
without stopping what depends on it, so the container never stops.

A service that `boot` only waits for is restarted without a limit, every 5 seconds.

## Run one program without dinit

Once dinit runs, it exits 0 whatever its services did. It has no mechanism for
reporting that a service failed: `dinit.cc` ends in `return EXIT_SUCCESS`. A critical
service that fails to start still stops the container, and the container still
restarts under `restartPolicy: Always`, which is the common case. But under
`restartPolicy: OnFailure`, in a Job, or under a `docker run` whose caller reads
the status, a failed service reads as a clean success and nothing retries.
Measured against dinit 0.22.1.

A container that runs one program needs no dinit. Set `program` to its
command line, and `containerWrapper` runs `dinix-boot` instead: it applies the
`rootInit` steps (`dirs`, `mustExist`, copies, links), runs the program as its
child and stays PID 1 for it. It reaps orphans, passes signals on, and exits
with the program's status, or 128 plus the signal that ended it. dinit is not
in the image. `program` refuses services, `env-file` and
`users.installAtRuntime`.

## Let `dinitctl` reach the container's dinit

`socketPath` defaults to `/run/dinitctl`, dinit's own compiled-in path.

**dinit exits 1 at startup when it cannot create this socket.** On a read-only
root filesystem it must name a writable volume. Under Kubernetes that is
wherever an `emptyDir` is mounted. `/dev` does not serve: the container runtime
creates it mode 755 owned by root, so a container running as a normal user cannot
write there.

`containerWrapper` puts `DINIT_SOCKET_PATH` on its `dinitctl` and
`dinit-monitor`, so both work from an absolute store path with an empty
environment.

## Decide how many layers the configuration takes

Everything that dinix generates goes into one store path, `configDir`, because an
image usually gets one layer for each store path and the number of layers has a
limit. Set `consolidateConfig = false` when store paths are not layers, for
example when the runtime mounts them. Each piece is then a path of its own, and a
change to one service does not rebuild the others.
