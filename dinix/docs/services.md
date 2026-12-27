# Define services

`services.<name>` accepts every setting in
[DINIT-SERVICE(5)](https://davmac.org/projects/dinit/man-pages-html/dinit-service.5.html).
A setting the manual writes with a colon, such as `depends-on:`, takes a Nix
list here, and each element becomes its own line. Everything else becomes
`name = value`. Values are converted to strings, and a boolean becomes `true`
or `false`.

`command` and `stop-command` accept a derivation. dinix uses `meta.mainProgram`
when the derivation has one, and the store path itself otherwise, so both
`writeShellApplication` and `writeShellScript` work.

```nix
services.nginx = {
  command = pkgs.writeShellApplication {
    name = "nginx-launcher";
    runtimeInputs = [ pkgs.nginx ];
    text = "exec nginx -e stderr -g 'daemon off;'";
  };
  depends-on = [ "database" ];
  dinix.critical = true;
};
```

(start-a-service)=
## Start a service

dinit starts one service, `boot`, and everything that `boot` needs. A service that you
only declare is not part of that, so it stays stopped. `dinix.critical` attaches it:

| `dinix.critical` | dinit starts it | when it stops |
| --- | --- | --- |
| `true` | yes | every service stops, and dinit exits |
| `false` | yes | the other services go on |
| `null`, the default | no | |

A service that another one names in `depends-on` or `waits-for` starts with that one, and
needs no `dinix.critical`. `dinitctl start NAME` starts any service by hand. The rule is
the same in a container, in a virtual machine and with `dinit --user`.

## Use a service module

[Modular Services](https://nixos.org/manual/nixos/unstable/#modular-services)
are nixpkgs' portable service modules: a module says what to run without saying
who runs it, so one module works under systemd, under finit and under dinit.
dinix implements the interface, and `system.services.<name>` is where one goes.

```nix
system.services.tunnel = {
  imports = [ pkgs.ghostunnel.services.default ];
  ghostunnel = {
    listen = "127.0.0.1:8443";
    target = "127.0.0.1:8080";
    # The clients show no certificate.
    disableAuthentication = true;
    extraArguments = [ "--cert=/keys/tls.crt" "--key=/keys/tls.key" ];
  };
  dinit.service.dinix.critical = true;
};
```

An upstream module can do more under systemd than here. This one passes its own
`cert` and `key` options to systemd only, so `extraArguments` names the files.

A module in `system.services` starts by the same rule. Inside the entry the option is
`dinit.service.dinix.critical`, as above. `services.tunnel.dinix.critical` sets the same
one from outside.

Each entry becomes a dinit service of the same name, and a sub-service becomes
`<parent>-<child>`. A module carries a file through `configData`, and reads
back where it landed from `configData.<name>.path`.

**Every service dinix authors is one of these**, in `services/`. The portable
layer declares no state, no user and no ownership, so dinix adds a `dinit` tree
beside it: `dinit.stateDir`, `dinit.dirs`, `dinit.mustExist`, `dinit.users`,
`dinit.groups`, and `dinit.service` for anything DINIT-SERVICE(5) takes. A
module reaches them through `lib.optionalAttrs (options ? dinit)` and still
evaluates where dinit is absent — the same way nixpkgs' own `php` module
carries its systemd and finit sections.

A ported service comes from dinix's own `services/` directory. `dinixSource` is the
archive that you import dinix from. Give the package of the service to
`importApply`, because a service module takes no `pkgs`:

```nix
{ pkgs, lib, ... }:
{
  system.services.cache = {
    imports = [ (lib.modules.importApply "${dinixSource}/services/redis.nix" { inherit (pkgs) redis; }) ];
    redis.port = 6380;
  };
}
```

[](service-modules.md) lists the ported services with their options.

## Trust public certificates

A container built from a Nix closure has no `/etc/ssl`. A program that falls
back to a compiled-in path finds nothing there and reports a certificate error
rather than a missing file, which sends the reader looking in the wrong place.

`caCertificates.enable` names the bundle to every service instead:

```nix
caCertificates.enable = true;
```

That puts `SSL_CERT_FILE`, `NIX_SSL_CERT_FILE`, `CURL_CA_BUNDLE` and
`GIT_SSL_CAINFO` in dinit's own environment file, so every service gets them.
No mount, no writable filesystem, and nothing enters the closure until the
option is on. `caCertificates.variables` takes more names — `REQUESTS_CA_BUNDLE`
for Python, say.

`caCertificates.file` is the bundle itself, for the program that insists on a
path and offers no way to be told. Mount that one file; the others need
nothing.
