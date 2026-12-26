# Where a project or package goes

Read this page before you add, or move, a project, a package, a Nix
library or a helper. Text marked **[Proposal]** is not decided yet.

## A top-level folder is a source

A top-level folder that `nix/members.nix` names is a *source*. One name
identifies a source in four places:

- the folder, `<name>/`;
- the exported repository, `github.com/nixidae/<name>`;
- the issue label, `source: <name>`;
- the root attribute and the key in `sources`, `sources.<name>`.

`dotgithub` is the one exception. It exports to `nixidae/.github`.

josh exports each source on every push to `main`. The exported repository
is a read-only mirror: no issues, no pull requests, no workflow.

A top-level folder that `nix/members.nix` does not name stays here: `docs/`,
`nix/`, `pkgs/`, and `routines/`, the instructions for repeated upkeep.

A folder boundary is not a pin boundary. Every source resolves from one
nixidae commit, through `nix/wire.nix`. A dependency between two folders
costs no pin. It costs a name that outside users also type.

A source can hold more than one project. `pynix/` holds libpynix, the
`pynix` CLI, pynix-lsp and pynix-review. A project is not its folder.

## Layers

A source depends only on sources in its own layer or a lower one, for its
build and its runtime. A library never depends on an application.

1. **Packaging and CI libraries.** nixvenv, ghanix.
2. **Nix from Python.** huggorm.
3. **Libraries for Nix tools.** The libraries in `pynix/` (libpynix, the
   shared helpers). kappy for Kubernetes.
4. **Applications.** The pynix CLI, pynix-lsp, pynix-review, easykubenix,
   modiff, havsorm, pydd, pynixd, nixkube, vivarium, dinix, pytest-agent.

Tests are the exception. A test may use any source, because all sources
come from one commit. For example, huggorm tests run in vivarium guests.

## When something gets its own folder

Give a project its own folder when one of these is true:

- **It has its own audience.** People outside nixidae use it, or will use
  it, without the other projects in the folder. Example: pytest-agent has
  no Nix knowledge and no nixidae dependency (nixidae/nixidae#347).
- **It has its own release or docs site.** It needs its own README, site
  or version line.
- **Consumers in a lower layer need it.** A shared library goes to its own
  folder when its consumers must not depend on the folder that holds it
  today. Example: ghanix is a source because nixkube wants it and has no
  pynix dependency to reach it through.
- **Its history says so.** It has its own past as a repository and its
  own users, and it changes with other folders only in repository-wide
  sweeps. Example: pynixd.

Keep a project inside an existing folder when all of these are true:
its users are the folder's users; it changes with the folder's other
projects (count commits that touch both, without repository-wide sweeps);
and no consumer below the folder's layer needs it.

Do not make a folder for a few functions. A folder costs a repository, a
label, a lock file and a members entry.

## Where shared code goes

### Shared Nix code

- **Monorepo plumbing** (CI rendering, josh, locks, pins, root checks):
  root `nix/` or `pkgs/`. A source never imports these files. `sources`
  has no key for them, and a derivation that references one rebuilds on
  every nixidae commit.
- **Tool configuration every source shares**: `nix/shared/`.
  `shared-config-update` copies it into each source. Never edit a copy.
- **A Nix library that two or more sources import** goes in the lowest
  source that every consumer may depend on and whose subject it is.
  In practice:
  - pyproject.nix packaging (`ps`, `mkApp`): nixvenv.
  - A Python package set backed by huggorm, per Nix lane
    (`lanes.<lane>.pythonSetWith`), and the lane names: huggorm.
  - The pynix package set (huggorm's set plus pynix's projects): pynix.
- **A recipe for a forked third-party package** goes in the lowest source
  whose own code needs that package. kr8s: kappy (`kappy/nix/kr8s.nix`).
  **[Proposal]** argcomplete: pynix (libpynix). anyio: pynixd. The fork
  itself stays a pin in `flake.lock`, never a source.

### Shared Python code

- A helper that two or more sources need goes in a library at the lowest
  layer that every consumer may import. Before you merge copies, make sure
  that they mean the same thing.
- **[Proposal]** Small Nix helpers in pure Python (`nix_string`,
  `store_root`) go in one stdlib-only project inside `pynix/`. libpynix
  stays the command-line layer and takes no unrelated helpers.
- **[Proposal]** Helpers for the root `pkgs/` tools (the subprocess `run`)
  go in a library under root `pkgs/`. It is not exported.
- A test helper goes in the project it tests. pynix's test helpers are
  `test-support`.

## Names

- Folder = repository = label suffix = `sources` key. A rename is a
  restructure, so choose the name once. Lowercase, with hyphens.
- A Python distribution in a folder starts with the folder name when it
  is the folder's own product, for example `pynix-lsp`.
- Do not name a folder after a part that can go away. "nanopynix" named a
  library that no longer exists.

## Add a source

1. Create the folder: `default.nix`, `flake.nix`, `nix/sources.nix` (from
   `shared-config-update`), `README.md`, `LICENSE`, `.gitignore`.
2. Write its `docs/`: [](documentation.md) gives the structure. Add it to
   `nix/projects.nix`.
3. Add it to `nix/members.nix`, to the root `.gitignore` allowlist
   (`!/<name>/`), to the lists in the root `default.nix`, to the project list of
   each form in `dotgithub/.github/ISSUE_TEMPLATE/`, and to the table below.
4. Create `nixidae/<name>` with issues and pull requests off. Add it to
   the `JOSH_EXPORT_TOKEN` token. Create the label `source: <name>`. If
   the repository or the token is missing, the export stops at this
   source, and later sources (alphabetical) are not exported.

## Move or rename a source

A plain `:/<new>` export starts a new history. It is not a fast-forward of
the old repository, so `josh-export` refuses it. Do it this way:

1. Land or park all open work in the old folder first. jj does not follow
   renames.
2. Rename the GitHub repository first. Git and issue URLs redirect.
   The docs move to `nixidae.org/<new>/`, and the old URL does not redirect.
3. In one commit: move the folder, change the members key and `repo`, and
   set `filter = ":rev(<=PARENT_SHA:/<old>,_:/<new>)"`. `PARENT_SHA` is the
   full SHA of the commit before the move. Update every `sources.<old>`
   and every path string. Before you push, `josh-export HEAD` must report
   the source as `ok`.
4. Change the label, and update links to the old docs URL.

To fold a source into another source, move the folder and remove its
members entry in one commit. A stale entry exports an empty tree as a
fast-forward, and josh pushes it. Then archive the old repository (do not
delete it: old issue URLs redirect through it) and relabel its issues.

To take a project out into a new source, use the same `:rev` filter with
the old subpath, for example `:/pynix/pytest-agent`. The new repository
has no history yet, so the full history goes with it.

## Sources

| source | what it is | layer |
| --- | --- | --- |
| `nixvenv` | Real Python venvs and pyproject.nix package sets from nixpkgs; release apps (`mkApp`) | 1 |
| `ghanix` | GitHub Actions workflows as Nix modules | 1 |
| `huggorm` | Nix C++ bindings for Python, generated from a Python DSL; the per-lane Python set | 2 |
| `kappy` | The kr8s apply engine; the kr8s fork's recipe | 3 |
| `pynix` | Python Nix clients: libpynix, the `pynix` CLI, pynix-lsp, pynix-review, test-support, the testing hook; the shared Nix helpers **[Proposal]** | 3-4 |
| `pynixd` | The Nix daemon protocol in Python | 4 |
| `easykubenix` | Kubernetes objects as Nix modules; the `ekn` CLI | 4 |
| `nixkube` | The Nix store in Kubernetes pods, through CSI and NRI | 4 |
| `vivarium` | NixOS tests on UML, QEMU, krun and container guests | 4 |
| `havsorm` | Salt states in Nix, evaluated by huggorm | 4 |
| `pydd` | Dynamic derivations planned in Python | 4 |
| `modiff` | A TUI that shows what a module edit changes and rebuilds | 4 |
| `dinix` | dinit services from Nix modules | 4 |
| `pytest-agent` | A pytest plugin for runs that an agent drives | 4 |
| `dotgithub` | The organisation profile and community files | - |

Root `nix/`, `pkgs/`, `docs/`, `routines/` and `.github/` are monorepo plumbing. They
are not sources and josh does not export them.
