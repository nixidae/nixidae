# npm projects

`pydd.node.npm` builds a project from its lock file, with one derivation for
each package. It reads the locks of npm, pnpm, bun and Yarn.

## Build a project

Put this in `default.nix`, beside `package.json` and the lock:

```{literalinclude} npm/default.nix
:language: nix
```

```{literalinclude} npm/package.json
:language: json
```

```console
$ nix build --file .
$ ./result/bin/hello
172800000 ms
```

The build installs every package, runs the script `build`, and then removes
the development dependencies. The result has the project in
`lib/node_modules/hello`, and its programs in `bin`.

| You want | Argument |
| --- | --- |
| other scripts | `scripts = [ "build:web" ]` |
| variables for those scripts | `scriptEnv = { VITE_API_URL = "/api"; }` |
| the development dependencies in the result | `omit = [ ]` |
| one member of a workspace | `members = [ "apps/server" ]` |

## Which lock

pydd reads the first of `package-lock.json`, `pnpm-lock.yaml`, `bun.lock` and
`yarn.lock` that the project holds. `lockfile` names another.

| Lock | What it needs |
| --- | --- |
| npm, version 2 or 3 | nothing; the only one that `lib.out` reads |
| pnpm 10 and 11, bun | nothing; the install scripts that the project allows run |
| pnpm 9, Yarn 1 | `installScripts`, with each package whose install script must run |
| Yarn 4 | `yarn-integrity.json`, written by a tool of pydd |

Yarn 4 hashes its own archive of a package, which Nix cannot check. pydd does
not read the locks of Yarn 2 and 3.
Run this after each change of `yarn.lock`, and commit the file:

```console
$ nix run --file https://github.com/nixidae/pydd/archive/main.tar.gz packages.yarn-integrity
```

## A package with an install script

The script runs without a network, with a C compiler, Python and node-gyp.
Name what else it needs in `package.json`:

```json
"pydd": { "buildTools": { "canvas": ["pkg-config", "cairo.dev", "cairo"] } }
```

A name is an attribute of nixpkgs. `buildTools` in Nix does the same, and
wins. `overrides.<package>.env` sets a variable for the script.

## Replace a package

```nix
overrides.ms.src = ./patched-ms;
```

pydd puts that directory or tarball wherever the lock installs `ms`.

## A git dependency

The lock has no hash for a git dependency, so give it. The error of the
planner names the URL:

```console
$ nix store prefetch-file --unpack <url>
```

```nix
outputHashes."isarray-2.0.5" = "sha256-…";
```

[The reference](../reference/npm.md) has every argument.
[The npm planner](../node.md) says how it works.
