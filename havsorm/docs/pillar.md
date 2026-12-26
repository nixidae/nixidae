# Write pillar in Nix

On the master:

```yaml
ext_pillar:
  - nix: /srv/nix-pillar/default.nix
```

The file is an attribute set, or a function that takes
`{ id, grains, pillar, salt, ... }`. `salt` calls a function of the master, as
[in an SLS](sls.md):

```nix
{ id, grains, pillar, ... }:
let roles = import ./roles.nix; in
{
  role = roles.${id} or "default";
  ntp.servers = if grains.os == "Leap" then [ "0.opensuse.pool.ntp.org" ] else [ ];
}
```

`pillar` holds what the earlier pillar sources gave. A relative path
names a file beside this one, on the master's disk. The dictionary form
also takes `store`:

```yaml
ext_pillar:
  - nix:
      file: /srv/nix-pillar/default.nix
      store: dummy://
```
