# Find a package or an option

`pynix search` reads the packages and the options of one target. The target is a
file or a flake.

## A package

```console
$ pynix search --file '<nixpkgs>' ripgrep
pkg ripgrep :: 15.2.0 -- Utility that combines the usability of The Silver Searcher with the raw speed of grep
pkg ripgrep-all :: 0.10.10 -- Ripgrep, but also search in PDFs, E-Books, Office documents, zip, tar.gz, and more
```

The name of a program works too: `rg` finds `ripgrep`.

The first search makes an index, which takes about a minute. Later searches take
two seconds. `--update-index` makes it again.

## An option of NixOS

Give it a configuration, and it searches the options that the configuration has,
with the modules that you import:

```console
$ pynix search --file '<nixpkgs/nixos>' --arg configuration ./configuration.nix \
    --options "nginx virtualHosts root"
opt services.nginx.virtualHosts.<name>.root :: null or absolute path -- The path of the web root directory.
```

In a flake:

```console
$ pynix search --flake .#nixosConfigurations.myhost --options nginx
```

Any target with an `options` attribute works, so home-manager and your own
`lib.evalModules` do too.

(browse)=
## Browse

Without a query, on a terminal, `pynix search` opens a full-screen list that
filters as you type:

```console
$ pynix search --file '<nixpkgs>'
```

```{recording} ../recordings/search.cast
:poster: 14

The query `ripgrep` goes in letter by letter, and the list below it gets shorter. The
arrow keys move through the packages.
```

The options of a configuration open in the same list. The lower part describes the
selected option:

```console
$ pynix search --file '<nixpkgs/nixos>' --arg configuration ./configuration.nix --options
```

```{recording} ../recordings/options.cast
:poster: 25

The query `nginx virtualHosts root` finds the option for the root directory of a virtual
host. The lower part shows its type, its description and its default.
```

## Use it in a script

`--json-output` prints each match with all its fields:

```console
$ pynix search --file '<nixpkgs>' --packages --json-output --limit 1 rg | jq -r '.[].attr'
```
