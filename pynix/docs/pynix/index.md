# Name a target

Most commands work on one target: an attribute of a file, or an output of a flake.

```console
$ pynix build --file ./default.nix --attr hello
$ pynix build --flake .#hello
$ pynix eval --expr '1 + 1'
```

## `--file`

`--file` takes a path, a `<name>` lookup path, a URL, or a flake reference,
and the reference may end with `#` and an attribute path:

```console
$ pynix eval --file ./default.nix#lib.version
$ pynix eval --file github:NixOS/nixpkgs/nixos-25.05#lib.version
```

A reference that no local path matches is fetched, and the file inside the
fetched tree is evaluated as an ordinary Nix file. This does not read
`flake.nix`, which is what `--flake` reads.

**A bare name asks the lookup path first, and the flake registry second.**
`--file` is the old-style door, and `NIX_PATH` is how a name became a tree
before flakes existed. `pynix eval --file nixpkgs#lib.version` therefore reads
`<nixpkgs>`, and it agrees with `nix-instantiate --eval '<nixpkgs>' -A
lib.version`. The registry answers only when the lookup path holds no such
name. A reference that names its scheme, such as `github:NixOS/nixpkgs`, skips
the lookup path.

`pynix registry` is what shows and changes that second answer. `pynix registry
list` prints every entry with the layer that holds it, and `add`, `remove` and
`pin` write the registry of the user. The four agree with `nix registry`.

## `--flake`

`--flake` resolves its `#` fragment the way the `nix` CLI resolves one. The
fragment is not one attribute path: each command holds a list of prefixes,
and the first path that resolves is the answer. `pynix build --flake
nixpkgs#hello` therefore tries `packages.<system>.hello`, then
`legacyPackages.<system>.hello`, and then `hello`.

Three rules follow:

- **A command decides its own prefixes.** `pynix develop` looks in
  `devShells.<system>.` first, and `pynix repl` starts at the outputs
  themselves.
- **No fragment takes a default.** `pynix build --flake .` builds
  `packages.<system>.default`, and `pynix develop --flake .` enters
  `devShells.<system>.default`.
- **A leading `.` turns every prefix off.** `--flake '.#.hello'` reads the
  output named `hello` at the top level, which a prefix would otherwise hide.

## `--attr`

`--attr` is different, and it stays different: it is one exact attribute
path, applied to whatever the target resolved to.
