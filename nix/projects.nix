# The projects on nixidae.org, in the order the landing page shows them: lists,
# because an attribute set would sort them by name. The root `docs.default`
# reads `tagline`; the landing page reads all of it. `trivia`, where set, is
# where the name comes from. `source`, where set, is the path under
# github.com/nixidae/ of a project that has no repository of its own.
{
  groups = [
    {
      title = "Nix from Python";
      intro = "Evaluate, build and talk to the store from Python, without shelling out to nix.";
      projects = [
        {
          name = "huggorm";
          trivia = "Swedish for the common European adder.";
          tagline = "Nix from Python: libstore, libexpr and libflake through nanobind.";
          blurb = "Nix C++ bindings generated from a declaration language written in Python. One declaration gives the binding, the type stubs and the async API.";
        }
        {
          name = "pynix";
          tagline = "A Nix CLI in Python.";
          blurb = "Build, eval, develop, repl, store and option search, on huggorm, plus a language server that understands the NixOS module system.";
        }
        {
          name = "pynixd";
          tagline = "A Nix daemon in Python.";
          blurb = "Its own store, sandbox and garbage collector, a build scheduler across machines, and plugins for derivations.";
        }
        {
          name = "pydd";
          tagline = "Dynamic derivations, planned in Python.";
          blurb = "One derivation per package, planned from a lock file, for Python, Rust and npm.";
        }
        {
          name = "pynix-review";
          source = "pynix/tree/main/pynix-review";
          tagline = "What a nixpkgs change rebuilds, layered by depth.";
          blurb = "Diffs two nixpkgs trees and shows what a change rebuilds, layer by layer, with build times.";
        }
        {
          name = "nixvenv";
          tagline = "A real Python venv from nixpkgs packages.";
          blurb = "A virtual environment built from nixpkgs, with no PYTHONPATH: sys.executable stays inside it.";
        }
      ];
    }
    {
      title = "Kubernetes";
      intro = "Manifests from the NixOS module system, and the Nix store inside pods.";
      projects = [
        {
          name = "easykubenix";
          trivia = "kubenix, but easier to use.";
          tagline = "Kubernetes objects as NixOS-style modules, and ekn, which applies them.";
          blurb = "Kubernetes manifests from NixOS modules, validated against an ephemeral kube-apiserver and applied with ekn.";
        }
        {
          name = "kappy";
          trivia = "kube apply.";
          tagline = "The apply engine of easykubenix, as a library.";
          blurb = "Server-side apply, prune and converge on kr8s, for any Python program.";
        }
        {
          name = "nixkube";
          trivia = "Nix and Kubernetes.";
          tagline = "A Nix store in Kubernetes pods, through CSI and NRI.";
          blurb = "Store paths, flake references and Nix expressions become pod volumes that live as long as the pod.";
        }
      ];
    }
    {
      title = "NixOS, services and CI";
      intro = "Tests, init and configuration, written as Nix modules.";
      projects = [
        {
          name = "vivarium";
          trivia = "An enclosure that holds several species. A test can hold several operating systems.";
          tagline = "NixOS integration tests that need no KVM.";
          blurb = "Guests run as User-Mode Linux, QEMU, libkrun or container processes, so a NixOS test is a derivation that passes or fails.";
        }
        {
          name = "dinix";
          tagline = "dinit services from Nix modules: containers, user sessions and VM init.";
          blurb = "Supervise several processes in one container image, a user session or a VM, configured as Nix modules.";
        }
        {
          name = "havsorm";
          trivia = "Swedish for sea serpent: a snake that lives in salt water.";
          tagline = "Salt states, pillar and reactors written in Nix.";
          blurb = "Salt states written in Nix and evaluated by huggorm.";
        }
        {
          name = "ghanix";
          tagline = "GitHub Actions workflows as NixOS modules.";
          blurb = "Typed GitHub Actions workflows from the module system, rendered to YAML.";
        }
      ];
    }
    {
      title = "Developer tools";
      intro = "Programs that show what a change did.";
      projects = [
        {
          name = "modiff";
          trivia = "A diff of modules.";
          tagline = "Edit a module configuration live, and see what each edit changes.";
          blurb = "Set one option of a NixOS, home-manager or other module configuration, and see each option it reaches and each derivation it rebuilds.";
        }
        {
          name = "pytest-agent";
          tagline = "A pytest plugin for test runs that a coding agent drives.";
          blurb = "A few lines on the terminal, and the full detail of each test on disk, with commands that say what broke and why.";
        }
      ];
    }
  ];
}
