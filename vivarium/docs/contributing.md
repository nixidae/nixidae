# Contribute to vivarium

vivarium is developed in [nixidae](https://github.com/nixidae/nixidae), in
`vivarium/`. The repository `nixidae/vivarium` is an export of that directory.
nixidae's
[CLAUDE.md](https://github.com/nixidae/nixidae/blob/main/CLAUDE.md#vivarium)
holds the rules, and [Architecture](architecture/index.md) tells which code does
each step.

## Where things are

| Path | What it holds |
| --- | --- |
| `lib.nix` | `mkTest`, `mkNode`, `fromNixosTest`: the `lib` output |
| `nixos-test.nix` | The nixos-test mapper |
| `default.nix` | The outputs: `lib`, `checks`, `packages` |
| `modules/` | The guest modules: the `vivarium` options, the backends, Kubernetes. `modules/recipes/` holds the recipes, and `modules/scripts/` Python programs that the guests run. A few more are beside their modules, such as `k8s-join.py`. |
| `pkgs/vivarium` | The runner, `vivarium-runner`: runs, phases, pauses, cleanup. It never evaluates. |
| `pkgs/vivarium-runner` | Guests, backends, networks, `Machine` |
| `pkgs/vivarium-agent` | The agent in a guest |
| `pkgs/vivarium-eval` | The `vivarium` command, on huggorm, and the MCP server |
| `pkgs/vivarium-k8s` | `vivarium_k8s`: makes the cluster, and asks its API from the host through kr8s |
| `pkgs/vivarium-lb` | The LoadBalancer controller on the router |
| `pkgs/uml-kernel` | The User-Mode Linux kernel |
| `tests/<name>/` | One check each. `tests/default.nix` holds the guests they share. |
| `tests/checks/` | The scripts of checks that read a finished run |
| `ci/` | The GitHub Actions workflows, in Nix |

## Run the checks

```console
$ nix build --file . checks.ruff checks.check-python checks.docs   # no guest boots
$ nix build --file . checks.lan                                     # two guests, as CI runs it
$ nix build --file . checks.lan.qemu                                # the same on QEMU
$ nix build --file . packages.vivarium-eval.tests                   # the command's own tests
```

`checks.docs` reads these pages. It fails when a driver command does not parse,
when a page names a function that `lib` does not have, when a function of `lib` has
no doc comment, or when the table of exit statuses is not the code's.
`checks.docGraphs` at the root of nixidae fails when a graph names code that is gone.

A check that boots guests is a directory in `tests/`: `tests/<name>/default.nix`
is a function that returns the test, and no list names it. `checks.ci-set` fails
when no CI job runs it and `byHand` in `ci/workflows.nix` gives no reason.

## Build a kernel incrementally

The UML kernel build takes a ccache directory from the host, so an edit of one
line takes 31 s and not 122 s:

```console
$ pynix build --file . --attr internal.umlKernelCcache --namespaced --sandbox-path /ccache=$HOME/.cache/uml-ccache
```

`--kernel [GUEST=]PATH` of a driver boots a kernel that you built by hand
(`checks.kernel-override`).

## CI

`ci/workflows.nix` is the source of the workflows. nixidae renders each one to
`.github/workflows/vivarium-<name>.yml`, and a check fails when the two differ.

```console
$ nix run --file . ci-workflow-update   # in nixidae, after an edit of ci/workflows.nix
```

The workflow runs once a day and by hand, not on a push. Two builds are slow,
and a cache holds each one after that: the UML kernel, from 8 to 46 minutes on
a runner, and the kernel of a dinix guest, about an hour.
