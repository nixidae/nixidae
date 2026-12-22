# pydd

pydd builds a Python, Cargo or npm project from its lock file, with one
derivation for each package. A planner reads the lock while Nix builds, and
writes those derivations. You generate no Nix file, and Nix downloads only
what the plan chooses.

```nix
let
  pydd =
    (import (builtins.fetchTarball "https://github.com/nixidae/pydd/archive/main.tar.gz") { })
    .lib.recursive;
in
pydd.python.uv { project = ./.; }
```

```console
$ nix build --file env.nix
$ ./result/bin/python -c 'import requests'
```

This needs the experimental features `ca-derivations`, `dynamic-derivations`
and `recursive-nix`. [Getting
started](https://nixidae.org/pydd/getting-started.html) has the settings, and
a mode for a Nix without `recursive-nix`.

- [Documentation](https://nixidae.org/pydd/)
- [Python](https://nixidae.org/pydd/guides/python.html),
  [Cargo](https://nixidae.org/pydd/guides/cargo.html) and
  [npm](https://nixidae.org/pydd/guides/npm.html) projects
- [Write a planner](https://nixidae.org/pydd/guides/planner.html) of your own
- [Contributing](https://nixidae.org/pydd/contributing.html): the layout, and
  the tests
- [Issues](https://github.com/nixidae/nixidae/issues?q=label%3A%22source%3A%20pydd%22)
