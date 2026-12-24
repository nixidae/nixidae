# Use the binary cache

CI pushes builds to `https://nixidae.cachix.org`. With that cache, Nix
downloads the large builds, such as huggorm and the User-Mode Linux kernel of
vivarium. Without it, your machine compiles them.

## Configure Nix

On NixOS, add this module:

```{literalinclude} cache/configuration.nix
:language: nix
```

On another system, add the same two settings to `/etc/nix/nix.conf`, then
restart the Nix daemon:

```text
extra-substituters = https://nixidae.cachix.org
extra-trusted-public-keys = nixidae.cachix.org-1:uCaVnitr9gF6HEQsBCFO7nAFaTpKMq9kiIFFvmh1tuA=
```

For one command, pass them as options. The daemon accepts them only from a
user in its `trusted-users`, and ignores them with a warning from another user:

```console
$ nix build --file test.nix \
    --extra-substituters https://nixidae.cachix.org \
    --extra-trusted-public-keys nixidae.cachix.org-1:uCaVnitr9gF6HEQsBCFO7nAFaTpKMq9kiIFFvmh1tuA=
```

## Get the paths that CI built

A store path depends on the nixpkgs that it is built from. The cache has the
paths of the nixpkgs that nixidae pins, so import a project with no `pkgs`:

```nix
import (builtins.fetchTarball "https://github.com/nixidae/vivarium/archive/main.tar.gz") { }
```

With `inherit pkgs;` the project uses your package set. Your system then has one
nixpkgs, and your machine builds the project itself.

The jobs of huggorm, pynix, easykubenix, modiff and vivarium push what they
build, mostly for `x86_64-linux`. No other job does, so your machine builds
pynixd and pydd, for example. nixkube has a cache of its own,
`https://nixkube.cachix.org`, and its manifests name it.

CI runs once a day. A package that changed since the last run is not in the
cache yet.

## See that it works

A dry run lists what Nix downloads and what it builds:

```console
$ nix build --dry-run --file https://github.com/nixidae/vivarium/archive/main.tar.gz packages.umlKernel
```

The kernel is under "will be fetched" when the cache has it, and under "will be
built" when it has not. A dry run prints nothing when your store has the path.
