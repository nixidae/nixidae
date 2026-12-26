# Contributing to Nixidae projects

Thanks for looking. These are the defaults for every repository in the
[Nixidae](https://github.com/nixidae) organisation. Individual repositories may
ship their own `CONTRIBUTING.md`, and where they do, that one wins.

## Where changes go

Every project lives in [nixidae/nixidae](https://github.com/nixidae/nixidae).
Open issues and pull requests there. Each project also has a repository of its
own, which an export writes on every push to `main`. A commit pushed to one of
those repositories does not come back, so do not open a pull request there.

## Before you write code

For anything more than a typo fix, **open an issue first**. These projects are
pre-1.0 and the shape of things changes; a short conversation up front is
cheaper than a rewrite after review. If an issue already exists, say on it that
you are picking it up.

Small, obviously-correct fixes — typos, broken links, a wrong flag in a doc
example — can go straight to a pull request.

## Setting up

Clone the monorepo, and work in the project's directory:

```bash
git clone https://github.com/nixidae/nixidae
cd nixidae/pynix
nix develop --file shell.nix      # or: direnv allow, where there is an .envrc
```

The shell holds the interpreter, the dependencies and the tools that CI uses.
huggorm's is `nix develop --file . shell`. dinix, ghanix, havsorm, nixvenv and
pydd have no shell of their own: their checks and commands run through Nix.

You should not need to install anything but Nix. If you do, that is a bug —
please report it.

Each project lists its tests and gates in
[CLAUDE.md](https://github.com/nixidae/nixidae/blob/main/CLAUDE.md), under its
own name. For pynix, from its directory:

```bash
pytest
nix build --file . checks.lint checks.format checks.types
```

A pull request runs the gates of the repository's root. Run them from there,
with a new file added to git first, because Nix reads only what git tracks:

```bash
nix build --file . checks.nixfmt checks.statix checks.licenses checks.sharedConfig checks.ciWorkflows checks.ciPins checks.pins \
  checks.docGraphs checks.callFlake checks.pythonpath checks.mypyIni
```

A workflow names each action by its full commit hash, with the tag or branch in a
comment: `uses = "actions/checkout@<commit>"; # v4`. `checks.ciPins` refuses a tag
or a branch.

It also builds the documentation, and fails on a dead link inside it. It runs the example
of each getting-started page. After a change to a page, run
`nix build --file . docs.default checks.docExamples`.

Some files are written by a command. Edit their source, then run it:

| Files | Source | Command, from the root |
| --- | --- | --- |
| `.github/workflows/<project>-*.yml` | the project's `ciTestWorkflows` | `nix run --file . ci-workflow-update` |
| `<project>/nix/shared/`, `<project>/nix/sources.nix` | `nix/shared/` | `nix run --file . shared-config-update` |
| the project tables of `README.md` and `dotgithub/profile/README.md` | `nix/projects.nix` | `nix run --file . shared-config-update` |
| `<project>/flake.lock` | the maintainers write these when they land your change | none |

## Making the change

- **Match the surrounding code.** Naming, comment density and idiom vary
  between the Python and the Nix halves of a project — follow whichever you are
  in rather than importing habits from the other.
- **Keep commits focused.** One concern per commit, with a message that says
  what changed and why. A commit that both fixes a bug and reformats a file is
  two commits.
- **Tests are expected** for behaviour changes and bug fixes. If the thing you
  fixed had no test, the pull request is a good place to add one.
- **Type checking is not optional.** The Python projects run
  [zuban](https://zubanls.com/) in strict mode; `ruff` handles linting and
  formatting. Both are in the dev shell.
- **Nix code is formatted and linted.** `nix run --file . nixfmt-update`, from
  the root, formats it with nixfmt. `statix` lints it.

## Opening the pull request

Fill in the template. The parts that matter most are what the change does and
how you convinced yourself it works — a reviewer who can reproduce your
reasoning reviews much faster than one who cannot.

Draft pull requests are welcome and are a good way to get early feedback on an
approach.

CI must be green before merge. If a check fails for reasons that look unrelated
to your change, say so in a comment rather than force-pushing repeatedly to
find out.

## Reviews

Expect review to be direct and to ask for changes. That is not a verdict on the
contribution; it is how the code gets better. Equally, push back if you think a
review comment is wrong — you may well be right.

Response times vary. Nixidae is maintained by people doing this alongside other
work, so a few days of quiet on a pull request is normal, not a snub. A polite
ping after a week is fine.

## Reporting bugs

Use the issue templates. The single most useful thing you can include is a
reproduction: the exact command, the input, and what happened versus what you
expected. `nix --version`, the operating system, and whether you are on the
flake's `main` or a release matter more often than you would think.

Security issues do **not** go in the issue tracker — see
[SECURITY.md](SECURITY.md).

## Licensing

Contributions are accepted under the licence of the repository you are
contributing to (Apache-2.0 unless that repository says otherwise). There is no
CLA.

## Conduct

Everything here happens under the [Code of Conduct](CODE_OF_CONDUCT.md).
