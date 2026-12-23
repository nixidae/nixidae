# Write an SLS file in Nix

The file is an attribute set of states:

```nix
#!nix
{
  hello."pkg.installed" = [ { name = "hello"; } ];
}
```

Or a function that takes what Salt knows about the minion:

```nix
#!nix
{ grains, pillar, saltenv, sls, ... }:
{
  "motd-${grains.id}"."file.managed" = [
    { name = "/etc/motd"; contents = "role: ${pillar.role}\n"; }
  ];
}
```

A Nix attribute set has no order, so Salt sees its states sorted by
name. To keep the order you wrote, use a list of sets with one state
each:

```nix
#!nix
[
  { first."test.nop" = [ ]; }
  { second."test.nop" = [ ]; }
]
```

A function must name its arguments. `x: ...` is refused.

A Nix error is a Salt render error. Its position reads `«string»:line:column`,
and the line is the line in the SLS file.

## Call Salt from Nix

A function that takes `salt` can call any execution function, as
Jinja's `salt['...']` does. A list is positional arguments, a set is
keyword arguments:

```nix
#!nix
{ salt, ... }:
let
  webs = salt "mine.get" { tgt = "roles:web"; tgt_type = "grain"; fun = "lab_ip"; };
in
{ lb."file.managed" = [ { name = "/etc/backends"; }
                       { contents = builtins.toJSON webs; } ]; }
```

The call runs when the evaluation reaches it, and its answer crosses as
JSON. The ext_pillar gets `salt` too, with the master's functions.

## Read files beside the SLS

A relative path names a file on Salt's fileserver, in the SLS's
saltenv:

```nix
#!nix
let ports = import ./ports.nix; in
{ web."test.nop" = [ { port = ports.http; } ]; }
```

The evaluator reads the saltenv through the render's file client: in a
state render that serves file_roots, and in a pillar SLS pillar_roots.
It lists the files once per render, and fetches a file the first time
Nix reads it. Salt caches that list for 20 seconds by default, so a new file
can take that long to appear. The tree appears in Nix at a store path named
`salt-<saltenv>`, which no store holds.

## Try an expression on a minion

```console
$ salt '*' havsorm.eval 'builtins.currentSystem'
$ salt '*' havsorm.eval '{ grains, ... }: grains.os'
```

The module is `havsorm`, because Salt's own `nix` module drives the
`nix-env` command.
