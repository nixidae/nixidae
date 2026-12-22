# Getting started

dinix is a function. It takes your `pkgs` and your modules, and it returns the
evaluated configuration with programs to run it.

## Write a configuration

Put this in `hello.nix`:

```{literalinclude} getting-started/hello.nix
:language: nix
```

`services.<name>` is one dinit service. `prepare` runs once. `web` starts when
`prepare` has finished, because `depends-on` names it.

## Run it

`config.userWrapper` holds `dinit`, which reads this configuration from the Nix
store. Build it, and run it as your own user:

```console
$ nix build --file hello.nix config.userWrapper
$ ./result/bin/dinit --user
ready
darkhttpd/1.17, copyright (c) 2003-2025 Emil Mikulic.
listening on: http://0.0.0.0:8080/
```

In a second terminal:

```console
$ curl localhost:8080
Hello World
$ ./result/bin/dinitctl --user list
```

Stop it with Ctrl-C. dinit stops the services in the reverse order.

A mistake in a service, such as a dependency that does not exist, fails the
build: `dinit-check` reads the configuration there. It reads `boot` and the
services that `boot` needs, so a service that nothing starts is not checked
([the defect](https://github.com/nixidae/nixidae/issues/2067)).

## What the function returns

`{ pkgs, lib, eval, options, config }`. These are the parts of `config` to build:

| attribute | what it is |
| --- | --- |
| `userWrapper` | dinit and its tools, for an ordinary user |
| `containerWrapper` | dinit as process 1 of a container |
| `systemWrapper` | dinit as the init of a virtual machine |
| `configDir` | everything that dinix generated, in one store path |

## Next steps

- [](containers.md) puts the configuration in an image.
- [](services.md) explains the settings, and how to use a ported service such as
  Redis or PostgreSQL.
