# Ship a program

A venv holds an interpreter and every script of every package. A user of your
program wants its command only. `lib.mkApp` gives that:

```nix
app = mkApp {
  name = "hello";
  inherit pythonSet;
};
```

[](package.md) has the whole file.

```console
$ nix build --file . app
$ ls result/bin
hello
$ ./result/bin/hello
hello from httpx 0.28.1
```

The other arguments add what a program often needs:

- `completions = true` writes shell completions for bash, zsh and fish. The
  program must answer them with argcomplete.
- `pathInputs = [ pkgs.git ]` puts programs that it runs on its `PATH`.
- `extraPaths` adds files to the package, such as manual pages.
- `caBundle = true` gives it a set of trusted certificates when it finds none.
  A program that loads them at start-up needs this to start in a Nix build.
- `malloc = pkgs.mimalloc` gives it another memory allocator, on Linux. A
  program that allocates much in native code can run faster with one. The
  programs that it starts keep their own.
- `venvPostFixup` is shell text that ends the build of the program's venv, for
  a cache that the program fills when it runs.

[The reference](reference.md) lists every argument.
