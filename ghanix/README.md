# ghanix

Write GitHub Actions workflows as NixOS modules, and get back plain values
that you write as YAML. A job that two workflows share is one definition, and
a value that four places need is computed once.

```nix
{ pkgs ? import <nixpkgs> { } }:
let
  ghalib = (import (builtins.fetchTarball "https://github.com/nixidae/ghanix/archive/main.tar.gz") {
    inherit (pkgs) lib;
  }).lib;
in
ghalib.evalWorkflow {
  name = "On commit";
  on.push = { };
  jobs.build = {
    runs-on = "ubuntu-latest";
    steps = [
      (ghalib.steps.checkout { })
      (ghalib.steps.installNix { })
      { run = "nix build --file ."; }
    ];
  };
}
```

ghanix needs `lib` from nixpkgs and nothing else: no flake, and no nixpkgs
source. A repository that pins its own nixpkgs can use it.

The documentation is at [nixidae.org/ghanix](https://nixidae.org/ghanix/):
rendering the files, a check for drift, and a reference of every option and
step.
