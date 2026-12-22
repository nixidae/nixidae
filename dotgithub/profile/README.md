<div align="center">

<img src="https://raw.githubusercontent.com/nixidae/.github/main/assets/nixidae.svg" alt="Nixidae" width="150">

# Nixidae

**Python and Nix, in both directions.**

</div>

Nixidae is the home of a set of related projects: Python libraries that drive
Nix, Nix tooling written in Python, and infrastructure that hands Nix store
paths to systems that were never designed to receive them.

They live in one repository, [nixidae/nixidae](https://github.com/nixidae/nixidae),
so a change that crosses two projects lands in one commit. Each project is also
exported to a repository of its own. [nixidae.org](https://nixidae.org/) holds
the documentation of every project. They share a
premise — that Nix is worth talking to from a real programming language, and
that Python is a good one for the job.

## The name

*Pythonidae* is the taxonomic family containing every python. *Nixidae* is the
sister family: same constrictor grip, same refusal to let go of anything it has
got hold of, but it reproduces by pure function of its inputs and will not enter
a habitat unless the entire habitat is in its closure.

Non-venomous. Bites anyway if you pass `--impure`.

## Projects

<!-- projects:start: from nix/projects.nix, by `nix run --file . shared-config-update` -->

### Nix from Python

Evaluate, build and talk to the store from Python, without shelling out to nix.

| Project | What it is | Code |
| --- | --- | --- |
| [**huggorm**](https://nixidae.org/huggorm/) | Nix from Python: libstore, libexpr and libflake through nanobind. Nix C++ bindings generated from a declaration language written in Python. One declaration gives the binding, the type stubs and the async API. | [huggorm](https://github.com/nixidae/huggorm) |
| [**pynix**](https://nixidae.org/pynix/) | A Nix CLI in Python. Build, eval, develop, repl, store and option search, on huggorm, plus a language server that understands the NixOS module system. | [pynix](https://github.com/nixidae/pynix) |
| [**pynixd**](https://nixidae.org/pynixd/) | A Nix daemon in Python. Its own store, sandbox and garbage collector, a build scheduler across machines, and plugins for derivations. | [pynixd](https://github.com/nixidae/pynixd) |
| [**pydd**](https://nixidae.org/pydd/) | Dynamic derivations, planned in Python. One derivation per package, planned from a lock file, for Python, Rust and npm. | [pydd](https://github.com/nixidae/pydd) |
| [**pynix-review**](https://nixidae.org/pynix-review/) | What a nixpkgs change rebuilds, layered by depth. Diffs two nixpkgs trees and shows what a change rebuilds, layer by layer, with build times. | [pynix-review](https://github.com/nixidae/pynix/tree/main/pynix-review) |
| [**nixvenv**](https://nixidae.org/nixvenv/) | A real Python venv from nixpkgs packages. A virtual environment built from nixpkgs, with no PYTHONPATH: sys.executable stays inside it. | [nixvenv](https://github.com/nixidae/nixvenv) |

### Kubernetes

Manifests from the NixOS module system, and the Nix store inside pods.

| Project | What it is | Code |
| --- | --- | --- |
| [**easykubenix**](https://nixidae.org/easykubenix/) | Kubernetes objects as NixOS-style modules, and ekn, which applies them. Kubernetes manifests from NixOS modules, validated against an ephemeral kube-apiserver and applied with ekn. | [easykubenix](https://github.com/nixidae/easykubenix) |
| [**kappy**](https://nixidae.org/kappy/) | The apply engine of easykubenix, as a library. Server-side apply, prune and converge on kr8s, for any Python program. | [kappy](https://github.com/nixidae/kappy) |
| [**nixkube**](https://nixidae.org/nixkube/) | A Nix store in Kubernetes pods, through CSI and NRI. Store paths, flake references and Nix expressions become pod volumes that live as long as the pod. | [nixkube](https://github.com/nixidae/nixkube) |

### NixOS, services and CI

Tests, init and configuration, written as Nix modules.

| Project | What it is | Code |
| --- | --- | --- |
| [**vivarium**](https://nixidae.org/vivarium/) | NixOS integration tests that need no KVM. Guests run as User-Mode Linux, QEMU or container processes, so a NixOS test is a derivation that passes or fails. | [vivarium](https://github.com/nixidae/vivarium) |
| [**dinix**](https://nixidae.org/dinix/) | dinit services from Nix modules: containers, user sessions and VM init. Supervise several processes in one container image, a user session or a VM, configured as Nix modules. | [dinix](https://github.com/nixidae/dinix) |
| [**havsorm**](https://nixidae.org/havsorm/) | Salt states, pillar and reactors written in Nix. Salt states written in Nix and evaluated by huggorm. | [havsorm](https://github.com/nixidae/havsorm) |
| [**ghanix**](https://nixidae.org/ghanix/) | GitHub Actions workflows as NixOS modules. Typed GitHub Actions workflows from the module system, rendered to YAML. | [ghanix](https://github.com/nixidae/ghanix) |

### Developer tools

Programs that show what a change did.

| Project | What it is | Code |
| --- | --- | --- |
| [**modiff**](https://nixidae.org/modiff/) | Edit a module configuration live, and see what each edit changes. Set one option of a NixOS, home-manager or other module configuration, and see each option it reaches and each derivation it rebuilds. | [modiff](https://github.com/nixidae/modiff) |
| [**pytest-agent**](https://nixidae.org/pytest-agent/) | A pytest plugin for test runs that a coding agent drives. A few lines on the terminal, and the full detail of each test on disk, with commands that say what broke and why. | [pytest-agent](https://github.com/nixidae/pytest-agent) |

<!-- projects:end -->

## How the pieces fit

```mermaid
flowchart TD
    huggorm["huggorm<br/><i>Nix, as a Python library</i>"]
    pynix["pynix<br/><i>CLI + language server</i>"]
    pynixd["pynixd<br/><i>a Nix daemon</i>"]
    ekn["easykubenix<br/><i>manifests from modules</i>"]
    nixkube["nixkube<br/><i>/nix inside pods</i>"]

    huggorm --> pynix
    huggorm --> ekn
    ekn --> nixkube
    pynixd -. "remote builds" .-> nixkube

    subgraph Python
        huggorm
        pynix
        pynixd
    end
    subgraph Kubernetes
        ekn
        nixkube
    end
```

`huggorm` is the foundation: everything that needs to evaluate or build
without shelling out to the `nix` binary goes through it. `pynix` is what that
looks like as a tool you actually type. `pynixd` is a Nix
daemon: it has its own store and sandbox, and it schedules builds across
machines.
`easykubenix` and `nixkube` are the Kubernetes end: one produces the manifests,
the other makes the store available to the pods they describe.

## Where to start

- **Curious what Nix-from-Python looks like?** Read the
  [first steps with huggorm](https://nixidae.org/huggorm/getting-started.html).
- **Want a Nix CLI with option search, or a language server?**
  [Install pynix](https://nixidae.org/pynix/getting-started.html).
- **Running Nix builds across machines?**
  [Set up pynixd](https://nixidae.org/pynixd/getting-started.html).
- **Running Nix in Kubernetes?**
  [Deploy nixkube](https://nixidae.org/nixkube/getting-started.html).

## Status

Every project lives in [nixidae/nixidae](https://github.com/nixidae/nixidae).
The repositories above moved here from [@Lillecarl](https://github.com/Lillecarl);
GitHub keeps the old URLs working.

Everything here is pre-1.0 and moving. Issues and pull requests are welcome on
[nixidae/nixidae](https://github.com/nixidae/nixidae) — see [CONTRIBUTING.md](https://github.com/nixidae/.github/blob/main/CONTRIBUTING.md)
for how that works, and [SECURITY.md](https://github.com/nixidae/.github/blob/main/SECURITY.md)
if you have found something that should not be reported in public.

---

<sub>

"Python" and the Python logos are trademarks of the Python Software Foundation,
used with permission. Nixidae is not affiliated with the Python Software
Foundation.

The Nixidae mark also incorporates the NixOS logo, © NixOS contributors,
licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
Nixidae is not affiliated with the NixOS Foundation.

</sub>
