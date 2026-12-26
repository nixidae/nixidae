# The Python planner

Python makes every packaging decision, and Nix builds every step. uv2nix and
pyproject.nix do both in the Nix language, with their own copy of PEP 440
(versions), PEP 508 (markers) and PEP 425 (tags). pydd calls `packaging`, the
reference implementation of all three, inside a build.

```{graphviz} architecture.dot
```

## Three phases

| Phase | Where | Produces |
| --- | --- | --- |
| evaluate | your evaluator | a fetch for each file of the lock, and the planner |
| plan | the planner's build | one derivation for each package that the target needs |
| build | the builder | the environment |

### Evaluate, and build nothing

`lib/python/uv.nix` reads `uv.lock`, and makes one `fetchurl` for each file of
each package. It reads no wheel tag, evaluates no marker, and does not choose
between a wheel and a source distribution.

`lib/python/planner.nix` gives the planner a **menu**: the `.drv` and the
output path of each file, without the dependency on the output. So Nix
downloads only what the planner chooses. [A git source](facts.md#fact-git) is
the exception: it is fetched here.

### Plan, inside the sandbox

`pydd.python._environment` takes five steps:

1. **Refuse a stale lock.** `_freshness` compares the lock with each
   `pyproject.toml`, and `_workspace` finds the members.
2. **Resolve.** `_uvlock` walks the lock for the target: which fork, which
   extras, which groups. [It takes uv's steps](facts.md#fact-uv-walk).
3. **Choose a file for each package.** `_select` takes the best wheel, or the
   source distribution when no wheel fits.
4. **Write the plan document.** `_plan` makes one node for each step. A reader
   of another lock format writes the same document.
5. **Turn the document into derivations, and submit the root.** `graph.nix`
   says how each kind of node builds. A mode evaluates it in the planner, or
   renders the same derivations in Python.

### Build the graph

| Node | Does |
| --- | --- |
| wheel | installs one wheel with `pypa/installer` |
| sdist planner | plans the build of one source distribution |
| local | runs one PEP 517 hook over a directory of yours |
| venv | links the packages into the environment |

**A planner can be a node.** A source distribution names its build backend
inside its archive. So its node is a planner that reads the archive, finds the
backend in the same lock, and submits the build. `sdistPlannerDepth` in
`planner.nix` bounds how deep they nest.

A node has a floating output: its path comes from what the build wrote. So a
changed planner that writes the same files gives the same environment.

## Who decides what

| Decision | Made in | Because |
| --- | --- | --- |
| is the lock current | `_freshness.py` | the planner has the lock and the declarations |
| which directories exist | `workspace.nix` | a member that the lock lacks is in no store path |
| which directories are members | `_workspace.py` | the rule is a glob, and `fnmatch` reads one |
| which fork, extras and groups | `_uvlock.py` | the rules are uv's |
| which file fits the target | `_select.py` | `packaging` implements the standards |
| which backend builds an archive | `_sdist.py` | the answer is in the archive |
| which hints, overrides and build backends apply | `environment.nix` | the rule is the same for each lock format |
| how a node builds | `graph.nix` | a build step is a derivation |
| where a file comes from | `uv.nix` | a fetch is a derivation |

## An environment and an application

The root is an environment, or an application when the call names one.

**An environment** has `bin/python`, `bin/activate`, `pyvenv.cfg` and the
programs of every package. In `environment.systemPackages` its `python` would
hide the system's.

**An application** has a link for each file that the named members installed:

```text
bin/ws-cli -> /nix/store/…-workspace-app-env/bin/ws-cli
```

The closure does not shrink, because each link names the environment. Both
come from one call: `env` is the environment of an application, and the two
share that store path.

[The interpreter](facts.md#fact-interpreter) is most of the size of both.
