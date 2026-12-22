# Cargo projects

`pydd.rust.cargo` builds a project from its `Cargo.lock`. Each library, build
script, proc-macro and binary is a derivation, so a change to your own crate
does not build its dependencies again.

It needs a mode with a socket: `lib.recursive`, or `lib.cli` on Nix master.
`lib.out` refuses it.

## Build and test

Put this in `default.nix`, beside `Cargo.toml` and `Cargo.lock`:

```{literalinclude} cargo/default.nix
:language: nix
```

```console
$ nix build --file .
$ ./result/bin/hello
1.3.0
```

`tests` runs every test of the project, and holds the log of each:

```console
$ nix build --file . tests
$ ls result
bin
hello-0.1.0-test-hello-run.log
```

`shell` has cargo, rustc, clippy, rustfmt and rust-analyzer, and the
libraries that the crates need:

```console
$ nix develop --file . shell
```

## Choose what cargo builds

The arguments are cargo's own flags:

```nix
pydd.rust.cargo {
  project = ./.;
  name = "tools";
  packages = [ "server" "client" ];
  features = [ "tls" ];
  noDefaultFeatures = true;
}
```

A workspace with no root package needs `name`.

## A crate that links a library

nixpkgs keeps a table of the libraries that crates need,
`defaultCrateOverrides`, and pydd reads it. So `openssl-sys` and `zstd-sys`
need nothing from you. Declare a crate that the table lacks in `Cargo.toml`:

```toml
[package.metadata.pydd.build-tools]
openssl-sys = ["pkg-config", "openssl.dev", "openssl"]

[package.metadata.pydd.overrides.zstd-sys]
env = { ZSTD_SYS_USE_PKG_CONFIG = "1" }
```

A name is an attribute of nixpkgs. A workspace uses
`[workspace.metadata.pydd]`. `buildTools` and `overrides` in Nix do the same,
and win.

## A git dependency

`Cargo.lock` has no hash for a git dependency, so give it:

```nix
outputHashes."itoa-1.0.15" = "sha256-…";
```

## A web build in the binary

`files` places a store path in the source before cargo reads it:

```nix
pydd.rust.cargo {
  project = ./server;
  files.dist = "${pydd.node.npm { project = ./web; }}/lib/node_modules/web/dist";
}
```

## Another platform

```nix
targetPkgs = pkgs.pkgsCross.aarch64-multiplatform;
```

[The reference](../reference/cargo.md) has every argument.
[The Cargo planner](../rust.md) says how it works.
