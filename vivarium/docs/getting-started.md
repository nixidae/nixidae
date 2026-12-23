# Getting started

A test is a set of guests and a set of phases. A guest is a NixOS module.
A phase is a Python file with one coroutine. `lib.mkTest` makes the test.

You need Nix on x86_64 Linux, with the `fetch-tree` feature or `flakes` in
`nix.conf`, and user namespaces. A test needs no `/dev/kvm`.

## Write a test

Put this in `test.nix`:

```{literalinclude} getting-started/test.nix
:language: nix
```

`boot` is a phase that every test has. It waits until each guest is up.

Put the phase in `check.py`:

```{literalinclude} getting-started/check.py
:language: python
```

## Run it

The first build compiles a User-Mode Linux kernel, which can take half an hour.
The [binary cache](https://nixidae.org/repo/cache.html) has that kernel.

```console
$ nix build --file test.nix --print-build-logs        # in the sandbox
$ nix run --file test.nix driver -- --out ./out        # by hand, output in ./out
```

The build fails when the test fails. A run by hand prints each phase and its
verdict, and writes its log, one file for each guest and `events.jsonl` to
`./out`.

## See a failure

Change `"hello"` in `check.py` to a command that fails, and run
`driverDebug`:

```console
$ nix run --file test.nix driverDebug -- --out ./out2
```

The run stops at the failure with the guest still up, and prints the commands
that reach into it. Run them in another terminal: the `exec` line runs Python
against the guest, and the `stop` line ends the run.

## Use your own nixpkgs

With no arguments, vivarium uses the nixpkgs that nixidae pins, and the cache
has the kernel for that one. To build the guests from your own package set, pass
it: `import (...) { pkgs = import <nixpkgs> { }; }`. Then your machine compiles
the kernel.

## Next

- [](guides/write-phases.md): what a phase can do.
- [](guides/debug-a-run.md): change a test against guests that are already up.
- [](guides/nixos-tests.md): run a test that you have for `nixosTest`.
- [](guides/environments.md): keep the guests, and work in them.
