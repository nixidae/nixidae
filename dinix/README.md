# dinix

Build [dinit](https://davmac.org/projects/dinit) service configurations with
the NixOS module system.

dinix renders a services directory, checks it with `dinit-check` at build time,
and wraps `dinit` so it finds that directory with no arguments. The main use is
supervising several processes inside one container image built from a Nix
closure.

```nix
{ pkgs ? import <nixpkgs> { } }:
import (builtins.fetchTarball "https://github.com/nixidae/dinix/archive/main.tar.gz") {
  inherit pkgs;
  modules = [
    {
      services.web = {
        type = "process";
        command = "${pkgs.lib.getExe pkgs.darkhttpd} ${./.} --port 8080";
        # dinit exits when this service stops.
        dinix.critical = true;
      };
    }
  ];
}
```

```console
$ nix build --file hello.nix config.userWrapper
$ ./result/bin/dinit --user
```

`config.containerWrapper` is the same services as process 1 of a container.

The documentation is at [nixidae.org/dinix](https://nixidae.org/dinix/): the
guides, every option, and the ported services (Redis, PostgreSQL, OpenSSH and
more). [PORTING.md](PORTING.md) says how to port another one.
