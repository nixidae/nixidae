# nixidae

One repository, fifteen sources (`nix/members.nix`): fourteen projects and `dotgithub`, the organisation's `.github` repository. josh exports each source to its own repository on every push to `main`, with the source's original commit hashes. nixidae/nixidae#4.

This is the only shared instruction file. Shared rules first, then one section per source under **Sources**. A source with no section has no rules of its own.

## Rules

- Where a new project, package, Nix library or helper goes, and how to add, move or fold a source: `docs/placement.md`. Read it first.
- Commit here only. A push straight to an exported repository is not brought back, and the next export refuses to overwrite it.
- One tracker: nixidae/nixidae. Every issue of the exported repositories moved here on 2026-10-19. Every exported repository has issues and pull requests turned off; a new source's repository is created that way (`gh api -X PATCH repos/nixidae/<source> -F has_issues=false -F has_pull_requests=false`). An old `nixidae/<source>#N` URL redirects, but `gh issue view` on it fails: use `gh api repos/nixidae/<source>/issues/N --jq .html_url`, or `nix/issue-migration/map.jsonl`.
- Labels: one `source: <name>` per issue (`source: monorepo` for josh, lock-subtrees, shared CI and pins), plus `upstream` or `needs decision` when they apply. The kind is the issue type (Bug, Feature, Task), not a label.
- `user-initiated`: Agent never starts it; User does. Sub-items the issue marks for agents are open (#866: nanopynix to huggorm).
- `off-main`: work on its own bookmark in its own workspace; nothing lands on `main` (#868: fix).
- Tests run here only. An exported repository has no workflow; the root's `pages.yml` deploys every docs site.
- kr8s, containerd, anyio, cel-python and flake-compatish are not sources. Each is a pin in `flake.lock`; an ignored checkout at `./<name>` replaces the pin. kr8s, containerd, anyio and cel-python patches must stand as upstream pull requests. pynixd alone takes the anyio fork; every other source gets nixpkgs' anyio.
- No gate runs kr8s' own suite (it needs a pip venv and a kind cluster). Run it before landing a change to the kr8s pin. Its 568 tests are a floor: a change that passed them still broke server-side apply.
- Shared tool configuration lives in `nix/shared/`. Edit it there, then `nix run --file . shared-config-update`; never edit `<source>/nix/shared/` or `<source>/nix/sources.nix` by hand (the template is `nix/shared/sources.nix.in`).
- Nix is formatted with nixfmt: `nix run --file . nixfmt-update`. `checks.nixfmt` fails on an unformatted tracked `.nix` file.
- Nix is linted with statix (`nix/statix.toml`): `checks.statix`. `nix run --file . statix-fix` applies its fixes, and drops comments inside parentheses it removes: diff the comments after it.
- A source's test workflows are `ciTestWorkflows` in its `default.nix`. Edit those, then `nix run --file . ci-workflow-update`. Never edit `.github/workflows/<source>-*.yml` by hand.
- A push starts no source's tests (`triggers` in `nix/ci.nix`): each runs once a day and by hand. A pushed tag still starts its workflow. Only the root's `checks` and `josh export` run on every push. To test a commit on a runner, landed or not: `nix run --file . ci-cli -- run <source>-<name> [--rev REV] [--select GROUP_OR_CASE ...]` (`pkgs/ci`). It pushes `ci/<change>-<commit>`, dispatches, forgets the bookmark, and prints the run as JSON; the run deletes the branch, and `pins.yml` sweeps leftovers. `--select` works where the workflow declares the input (ghanix `dynamicMatrix`).
- CI and its caches (maintainer, 2026-12-27):
  - pynixd is CI's Nix daemon, also where it is slower than nix-daemon: we run our own software. No `install-nix-action` and no `cachix-action` in a job on pynixd: ghanix (`nix.install.daemon = "pynixd"`) configures pynixd, the caches and the shared builder itself, and pushes with nixpkgs' `cachix`.
  - A workflow written by hand uses `./.github/actions/nix` after its checkout, and ends with an `if: always()` step `pynixd gha-cache wait`. The action is rendered: edit `rootAction` in `nix/ci.nix`, then `nix run --file . ci-workflow-update`.
  - A source's job says `ghanix.nix.install.enable = true`; `nixDefaults` in `nix/ci.nix` adds pynixd, nixidae.cachix.org (read only), the GitHub Actions cache and the shared builder. A job that pushes what it builds sets `nix.cachix.skipPush = false`.
  - `daemon = "nix"` only for a job that needs a named Nix version, builds pynixd's tarball or compares pynixd with nix-daemon, and for pynix's macOS job (nixidae/nixidae#2277).
  - Every job that installs Nix reads `nixidae.cachix.org`; `checks.ciWorkflows` fails on one that does not. Another cache (`nixkube`) comes beside it, not in its place. pynixd asks the GitHub Actions cache last.
  - A runner syncs nothing to disk (`fsync-metadata = false`).
  - Final artifacts go to cachix: `.github/workflows/cache.yml` pushes `published` (`default.nix`), each project's `packages`, once a day.
- Moving pins: `nixpkgs` and `nix-master` (NixOS/nix master; `nix/shared/nix-master.nix` points `nixVersions.git` at it, applied wherever a source imports nixpkgs). `.github/workflows/pins.yml` runs `pkgs/pins`: `pins bump` daily updates both, force-pushes `pins/daily` and dispatches every daily workflow (`ciDailyWorkflows`) there; `pins land`, every three hours, pushes main with the tested pins once none of those regressed: a workflow that passes on main must pass on `pins/daily`, and one red on main does not hold the pins. The same job moves the CI actions to published releases at least 14 days old, when the secret `PINS_TOKEN` exists; by hand: `nix run --file . pins -- actions`, then land. Never write a newer action SHA by hand. Never push `pins/daily` by hand.
- Every test that can run in a build sandbox is a derivation the workflow builds (`checks.*`), so its inputs build on dynhetz (`nix/remote-builder.nix`). Tests themselves run on the runner, which has the memory: a vivarium guest run prefers a local build, and the builder does not offer `nixos-test`. A workflow step that runs a test outside `nix build` states why, or names its issue.
- A sibling import passes `sources`: `import sources.<name> { inherit pkgs sources; }`. Without it the sibling reads its own `nix/sources.nix` from its store copy and fetches the nixidae commit its lock names: a second, older set of sources.
- No source is a flake build. `<source>/nix/sources.nix` asks nixidae where every dependency lives; `nix build --file <source> <attr>` is the way in. A source's `flake.nix` is a surface that calls `default.nix`; lock-subtrees writes its `flake.lock`.
- The pins live in the root `flake.lock`. A dependency moves when that file moves, so CI and a local run build the same derivation.
- `<source>/docs/architecture/` says step by step what the code does. A change to a step, a default or a failure changes its page and graph in the same commit: `checks.docGraphs` holds the names to the code, not the sentences. Shape: `docs/documentation.md`.
- jj: a new file reaches a build only after a jj command has snapshotted it (it is then intent-to-add in git's index, which `fetchGit` reads).
- jj workspaces: add one with `jj workspace add --colocate` (jj >= 0.46), so it gets a git worktree that `fetchGit` reads. A workspace without `.git` refuses to evaluate; `jj git colocation enable` converts it.

## Landing

```sh
pyjj commit -m ...                  # the work, in as many commits as it needs
pyjj wf land                        # fetches main, drops stale lock commits, rebases onto main, runs lock-subtrees, moves main
pyjj git push --bookmark main
```

`main` moves forward only. Any workspace lands its own work; there is no landing workspace. Never `bookmark set main` by hand. Do not run lock-subtrees before landing, and never resolve a conflict between two lock commits: `wf land` regenerates the locks after its rebase (repo config `pyjj.land.generated` and `pyjj.land.generate`; `pyjj config list --repo` shows them). Two workspaces landing at once take turns. `Your work conflicts with main` names a real conflict in your own commits. A fresh clone sets the config once:

```sh
pyjj config set --repo 'revset-aliases."locks()"' 'description(substring:"Written by lock-subtrees.")'
pyjj config set --repo pyjj.land.generated 'locks()'
pyjj config set --repo pyjj.land.generate 'nix run --file . lock-subtrees'
pyjj config set --repo revsets.log 'builtin_log() ~ locks()'
```

The default log hides lock commits. `pyjj log -r 'locks()'` lists them; add `| locks()` to a revset to see them in place.

The push starts the `josh export` run: `lock-subtrees --check` and `josh-export --verify --push`. Landing ends at the push; do not wait for that run. `wf land` fetches `main` first (offline: it warns and goes on). `pins land` pushes main from CI, so a push can still be refused: run `pyjj wf land` again, then push. A landed commit is shared, pushed or not: any workspace's push publishes it. Make its content, comments and message final before landing, and change it later only with a new commit on top. josh runs in CI only: its vendored libgit2 refuses the `relativeworktrees` extension that a colocated jj workspace sets.

### Git hooks

Enable them once per clone:

```sh
git config core.hooksPath nix/githooks
pyjj config set --repo pyjj.git-push-hooks true   # pyjj runs pre-push too; jj never does (it pushes with --no-verify)
```

- `pre-push` runs `lock-subtrees --pre-push`. It refuses a push of `main` that deletes it, moves it backwards or sideways, or carries a lock that names a commit with other changes since. It runs git only, no nix.
- `post-checkout` copies the untracked paths `.wscopy` names (`CLAUDE.local.md`, `.claude/settings.local.json`) from the main checkout into a new `git worktree add`. `pyjj workspace add` does the same copy itself, with no hook.

Without jj: commit the work, rebase onto `origin/main`, run `nix run --file . lock-subtrees` (it commits the locks with git), fast-forward `main`, push.

## Gates

```sh
nix build --file . checks.ciWorkflows checks.ciPins checks.pins checks.callFlake checks.docGraphs checks.licenses checks.pythonpath checks.mypyIni checks.sharedConfig checks.nixfmt checks.statix
nix run --file . lock-subtrees -- --check
nix build --file . docs.default       # when docs changed: every site, and every link inside them
```

`docs/documentation.md`: what a README and a site hold, and how to check them. Each source's own gates are in its section below.

## Personal instructions

This file holds what is true for everyone. One person's workflow goes in `.claude/claudemd/<name>.md`. Claude Code loads it through a gitignored `CLAUDE.local.md` at the root that holds one line, `@.claude/claudemd/<name>.md`. Each checkout needs its own copy of that line; a new workspace gets it through `.wscopy` (see Git hooks).

## Shared conventions

### Dev shells

A source's tools (pytest, ruff, zuban, nixfmt) run in that source's dev shell. Its `shell.nix`: easykubenix, kappy, modiff, nixkube, pynix (and `pynix-review`), pynixd, pytest-agent, vivarium. `nix develop --file . shell` in huggorm. dinix, ghanix, havsorm, nixvenv and pydd have none: their gates run in the sandbox. Use the dev shell's tool, not one off PATH: it is the version the gate runs.

### Commits

- Commit each piece when it is complete and its tests pass. One commit says one thing. A subject that needs "and" is two commits.
- `Closes #N` on its own line at the end of the body when the commit completes nixidae/nixidae#N; one line per issue. `Refs #N` for a part. GitHub closes the issue when the commit reaches `main`.
- Never close an issue by hand ahead of the commit. A decision that ends without code gets a closing comment that says what was decided.
- Prose (docs, comments, commit messages, error messages): ASD-STE100. One topic per sentence, active voice, simple tense, one word per meaning. pynix commit subjects carry a Conventional Commits prefix (`fix(tests):`); ASD-STE100 applies after it.

### Issues

- `gh issue create --repo nixidae/nixidae --label "source: <name>"`. Never git-bug: its `refs/bugs/*` are fetched and pushed by nothing, so nobody sees the issue.
- Inside a source's files, write `nixidae/nixidae#N`: a bare `#N` links nowhere in the exported repository. A bare `#N` in a source's older files and history is that source's old number; `nix/issue-migration/map.jsonl` maps it.
- An issue, PR or comment body an agent writes ends with `---` and `Assisted-By: <model>`.
- Work named and not done gets an issue. Comment measurements on the issue when taken. Record what turned out wrong, and what refuted it.

### Python

- `from __future__ import annotations`; never a string type hint.
- Imports at the top. A lazy import only to break a cycle; first try moving the shared types to a neutral module.
- Order: `__future__`, stdlib, third-party, first-party, `if TYPE_CHECKING:` (type-only imports, last; pynix bans it), module constants, code.
- Re-export: `from .m import Name as Name`, one multi-line block.
- No `assert` outside `tests/`: `if ...: raise ...`. For the type checker, a local alias or `if x is None: raise`.
- No `except Exception: pass`. Log the unexpected; `contextlib.suppress(...)` with a comment for the expected.
- A suppression names its rule and gives its reason: `# type: ignore[rule]  # reason` (zuban and mypy refuse text after `]` without a second `#`), `# noqa: RULE -- reason`.
- `pathlib.Path` for anything that is not wire protocol; to `str` as late as possible. `time.monotonic()` for a duration; `anyio.current_time()` for a value a cancel scope is measured against.
- Concurrency is anyio and structured. `nix/shared/ruff-anyio.toml` bans the asyncio task API (`create_task`, `gather`, `wait_for`, `asyncio.Lock`, `asyncio.sleep`, ...) and names the replacement; `kr8s.asyncio` is a module path, not one of them. Every task runs in a task group some caller owns. Timeouts: `anyio.fail_after` / `move_on_after`. A site that stays unstructured carries a comment saying why.
- Teardown under cancellation: `with anyio.CancelScope(shield=True):` around the whole teardown, bounded by `move_on_after`. Unshielded, `await process.wait()` in a `finally` never finishes and the child survives.
- Docstrings are reStructuredText, not Markdown: `docs/docstrings.md`. Also string constants a generator emits as docstrings (huggorm-gen `DOC`, `AIO_DOC`, `POLICY_DOC`). Inline code is a role (`:class:`, `:func:`, `:meth:`, `:attr:`, `:mod:`, `:exc:`, `:data:`, `:obj:`) or a double-backtick literal, never single backticks. A name in another module takes an explicit target: ``:meth:`Placer.assign <pynixd.placement.Placer.assign>` ``. Traps that fail the docs build: a letter straight after a literal or role needs an escaped space, `\\ ` in the Python source (` ``emplace``\\ d `); a code block follows `::` with blank lines around it; no `#`/`##` headings (bold label instead); no markup inside bold; blank lines around a list.
- Drive Nix through huggorm, never the `nix` CLI from Python: `Session()`, `session.store(uri=...)`, `store.is_valid_path`, `store.query_path_info`, `store.copy_closure`, `session.settings()` (ekn's `eval.py` `push_closure_to_store` and `storecheck.py` show the shape). Kubernetes through kr8s, never raw HTTP. A binding keeps distinct answers distinct (`is_valid_path` tells absent from unreachable; an exit code does not). Grep the dependency list before concluding there is no binding.

### Parallel work

- Independent work runs in parallel when it can be made so safely and without contorting the code (User, 2026-12-24). Serial needs a reason in a comment: shared state, an order the result depends on, or a measured cost (contention, memory, a remote's limits).
- Safe means: no new race on shared files, locks or rows; bounded concurrency; structured (an anyio task group, a bounded worker pool); errors and cancellation behave as in the serial path.
- Not by contortion: a change that spreads beyond the code it speeds up, or forks one code path into two, goes to an issue with its cost instead.
- Measure before and after. A parallel version that does not win stays serial, with the numbers in its comment.

### Comments

Default to none. A comment carries what the code cannot: why this way when an obvious alternative is wrong, a measured fact, a trap. Not: restating the line, narrating structure, history, or a log message repeated. Present tense.

### Test failures

- Assume Agent's change caused or exposed a failure. "Pre-existing", "unrelated", "flaky", "out of scope" need proof first: revert and show it still fails, run it on a clean baseline, or find a CI record from before the work. Without one: "I have not proven this is unrelated; debugging on the assumption my change caused it."
- Procedure: re-run the exact command; read the failure; review the diff; isolate the smallest failing test; smallest fix for the root cause; re-run it, then the wider set. Remove temporary logging.
- Keep the full pytest output; never judge from a filtered tail.
- Never change a test to match broken behaviour. Change it only when the intended behaviour changed, the old expectation is shown obsolete, and the reason is written down. No weakened assertion, skip or deleted coverage without that.
- A failure report names the command, the test, the message, whether it reproduced after the change, and why the fix reaches the root cause.
- Lost track of file state against the VCS, or a tool output looks corrupt: stop, re-read from disk. Read a whole file before rewriting it.

# Sources

## dinix

dinit service trees from Nix modules: a container's entrypoint, a user session, a VM's init. `default.nix` is the library (`import sources.dinix { inherit pkgs; modules = [ ... ]; }`); `dev.nix` holds the tests, tools and docs, and is the root's `dinix`.

### Gates and commands

Run from the nixidae root.

- `nix build --file . dinix.checks`: the gate. Every collection in every mode, both container tests (vivarium UML guests running podman), the Python packages, the docs. What CI builds (`dinix-tests.yml`). The container modes of collections over a minute are out: `extendedCollections` in `dev.nix`.
- `nix build --file . dinix.checksExtended`: those slow tests, and four tests again on krun and QEMU; `dinix-extended.yml` builds them on a schedule. A collection whose `root` or `user` mode passes a minute joins `extendedCollections`, with its measurement.
- One collection: `nix build --file . dinix.collections.<name>.{root,user,vm-root,vm-user}`; a port passes all four. By hand: `nix run --file . dinix.collections.<name>.root.driver -- --out DIR`.
- Python (`dinit-client/`, `tui/`): `nix run --file . dinix.test`, `dinix.lint`, `dinix.format`; they act on the working tree.

### Porting a service

Read `dinix/PORTING.md` first. `services/redis.nix` with `tests/collections/redis.nix` is the worked pair; `services/postgres.nix` is the hard one (sub-service, run-once init, `run-as`). Source libraries worth reading for the same service: services-flake `nix/services/<name>.nix` (MIT) and devenv `src/modules/services/<name>.nix` (Apache-2.0).

- Every service dinix authors is a NixOS Modular Service in `services/`. No `pkgs` argument: dependencies arrive through `lib.modules.importApply`.
- `config = lib.mkMerge [ ... ]`, not `//`, when both halves set the service's own option; `//` drops one silently.
- Render before running a test: the rendered service description shows a quoting or merge bug that the image build does not.
- State paths go on the command line, never inside a file the program reads: that makes one store path run rootful, rootless and uncontained. No flag for it: `env` in `process.argv` carries a variable or a `PATH` and still execs; a working directory is `dinit.service.working-dir`.
- A service's own configuration cannot decide which attributes it defines: `lib.optionalAttrs cfg.foo { dinit = ...; }` recurses, `lib.mkIf` does not.
- Check the package first: `meta.license.free`, and whether it is marked insecure.

### dinit service settings

The setting table is dinit's source, not mirrored here (`nix build --file /etc/nixpkgs dinit.src --no-link --print-out-paths`): `src/settings.cc` `all_settings[]` (names and assignment forms `:`, `=`, `+=`), `src/includes/dinit-settings.h`, `src/includes/load-service.h` (word splitting, quoting, `$` substitution, `options:` values), `doc/manpages/dinit-service.5.m4`. dinix renders `services.<name>` attribute names straight through, so an unknown setting fails dinit-check at build time. `options.nix` declares only settings that need list handling or a dinix sub-option (`depends-on`, `dinix.*`); the rest is the freeform type.

## easykubenix

### Gates and commands

Run from `easykubenix/`, in its dev shell: `pytest`, `zuban mypy`, `ruff check --fix`, `ruff check --config ruff-strict.toml`, `ruff format --check`, `nixfmt` over every tracked `.nix`.

- `nix build --file ./checks.nix all`: the doc-example gates plus `ekn-sandbox`, `ekn-completions`, `schema-check`, `nixfmt`, `validation-e2e`, `bootstrap-validation-e2e`, `tofu-render`, `tofu-schema`, `lint`, `format`, `types` (ruff strict and zuban over every tracked `.py`), and `cel-oracle` (`ekn.k8scel` held to Kubernetes' own CEL, `tools/celoracle`; run it when touching `ekn.schemacel` or `ekn.k8scel`). What CI builds; pytest still runs in `nix-shell` (nixidae/nixidae#1776). `nix build --file`, `nix run --file` and `nix-shell --run` must always work; nothing is gated behind a flake command.
- `validation-e2e`: a real etcd and kube-apiserver on 127.0.0.1 apply the full manifest set in the sandbox (nixidae/nixidae#358), ~10 s. Debug run: `nix run --file ./nix packages.validationScript`, with `validation.debug = true` in the module to see the control plane's output.
- `bootstrap-validation-e2e`: the same harness over `docs/examples/bootstrap`'s nested instance (ArgoCD's CRDs, then the `Application` that needs them). Separate because `kubernetes.generated` excludes a GitOps target's submodule objects by design.
- `tofu-render`: renders a `class = "tf"` unit, diffs `config.tf.json` against a literal, runs `tofu init` and `tofu validate` in the sandbox. No network there, so `tofu.providers` must pin the provider through the store. See `nix/tofu`.
- `tofu-schema`: `tofu.schemaCheck` (`ekn.tofuschema`) held to `tofu validate` case by case (`nix/tofu/schema.nix`, cases in `nix/tofu/differential.py`).
- Outside `all`: `tofu-registry` (registry providers, fetches an index of ~580 MB; run it when touching `easykubenix/lib/tofuRegistry.nix`) and `kubeapply` (a kubeadm cluster under UML runs `ekn _applyManifest`: CRD Established, workloads run, what a prune deletes; minutes of CPU; run it when touching `ekn.engine`, `ekn.kubeapply` or kappy; see `nix/kubeapply`).
- `checks.nixfmt` filters the tree to `*.nix` minus dot-directories, `result` links and `__pycache__`, so a new directory is covered with no list to extend.

### Rules

- `ekn/` is easykubenix's alone. ekn uses huggorm through its public API only. Never import `huggorm._*`.
- ekn does not opt into beartype; only pydantic resolves annotations at run time. So `TC001`/`TC002` are on, and `ruff-strict.toml` sets `runtime-evaluated-base-classes = ["pydantic.BaseModel"]`; without it those rules move a live model field type into `if TYPE_CHECKING:` and break imports.
- A library function that opens an API against a real cluster calls `clusterfence.require` right after `kubeclient.api(...)`, above anything that writes (`ekn.cluster.connect` is the shape). It checks `ekn.clusterUid`. Its command subclasses `cli.FencedCommand` and passes `--i-dont-know-which-cluster-this-is` on as `unidentified_cluster`. `_applyManifest` and `validate` are exempt: their apiserver is fresh in a Nix build.
- A command's logic is a library function in its own module (`ekn.render`, `ekn.cluster`, `ekn.validation.validate`, `ekn.kubeapply`): it returns its result and raises an `EknError` subclass. `Command.run` only maps flags to arguments, writes stdout, and reports. A program that imports ekn (solid) calls the function and enters `ekn.program.program` in its `main`.
- Process teardown: `ekn.validation.terminate_process` is the shape.
- `rich.traceback.install` in CLI entry points, with no locals unless `EKN_TRACEBACK_LOCALS=1`: an apply's locals hold decrypted credentials. `structlog`, `_log = structlog.get_logger()` at module level.
- Background work belongs to a task group, and a group cancels every sibling when a child raises: per-request work that may fail needs a wrapper that keeps `Exception` inside.
- Do not declare an option for what ekn can read at run time. Exception when what it can read is not what is meant: the deploying machine is not the fetching one. `ekn.assertCached` is a `listOf str`, not a bool over the deployer's substituters, because CI's `nix.conf` names three caches and a node carries one. What describes ekn itself, ekn reads; what describes another machine is data, in an option.

### Profiling

- `EKN_PROFILE=pyinstrument`: wall clock, async-aware; the only one that says what a command waits for. For `kubeapply`, `deploy`, anything network-bound. `EKN_PROFILE_FILE` (default `ekn.profile.html`), `EKN_PROFILE_INTERVAL` (default 0.001; raise it for a long run).
- `EKN_PROFILE=1`: cProfile, call counts for CPU-bound Python. One frame for every wait (`epoll.poll` 8.108 s of an 11.039 s render).
- `NIX_COUNT_CALLS=1 NIX_SHOW_STATS=1 NIX_SHOW_STATS_PATH=x.json nix eval ...`: evaluator call counts; deterministic under load.
- pyinstrument is not in the release build. A consumer shell that wants to profile takes `easykubenix.passthru.eknDevEnv`, not `.ekn`.
- Start the profiler inside the event loop; around `anyio.run` it charged 72% of a `clusterdiff` to `selectors.py:select`. `main` wraps `command.run()`; `tests/test_profile.py` holds both arms.
- A call count is not a time: removing ~30% of a render's calls bought 3.1% of the stage. State a saving in seconds or say "calls".
- No Python profiler sees the evaluator (huggorm's native code, on its own thread): ~2.8 s of an 8.2 s stage is attributed to nothing. Measure on a warm store, or an IFD build reads as evaluation.

## huggorm

### Purpose

huggorm binds Nix to Python and generates the binding from a declaration: one file per Nix class decides the C++ binding, the type stub, the wire policy and the async class (in process or on a server).

The destination is an evaluation service: one `EvalState` serving many connections over days, clients that detach and reclaim the same warm state, no re-evaluation of unchanged input, every non-store file an evaluation touched under a watch, registered expressions evaluated eagerly in the background. The RPC layer exists so the evaluator outlives the process that asked. nixidae/nixidae#553 holds the lifecycle contract. Audiences, unranked: the maintainer's Nix tooling, editor and direnv-style workflows, and people who want Nix from Python.

Milestone: a second client claims a live `EvalState`, and re-evaluating unchanged input does no re-evaluation. Watched files and eager evaluation come after.

### Rules

- Breaking compatibility is encouraged when it improves the codebase (maintainer, 2026-09-05). No name, wire field, constructor or signature is a reason to keep a worse shape. Say what broke in the commit. Still ask before an action irreversible outside the repo, or a choice between materially different work.
- Picking work, in order:
  0. Architecture first (maintainer, 2026-10-05). Every stage reads the typed model (`huggorm_gen/ir.py`, nixidae/nixidae#566); the runtime reads `Wire` descriptors the build emits. A rule lives on the model once; a type never crosses a stage as a string. Standing mandate: fix poor architecture anywhere; change the declaration DSL when a simpler spelling removes emitter work; add decl types where C++ needs a home (`Path = Annotated[pathlib.Path, Cxx("std::filesystem::path", ...), Async(...)]`), so no emitter keeps a mapping table. Every change to emitted code is deliberate: diff outputs against the parent commit's; a restructure shows an empty diff; an improvement is its own commit.
  1. A defect that can corrupt or silently drop a value. The named failure mode is the silent skip: an emitter skips what it does not recognise, or erases what a later reader needs (`pyerrors.module` stripped `cxx` lines off the cached tree, so a later translator caught nothing). Found so far: nixidae/nixidae#610, #612, #615, #619, #624, #625, #627.
  2. What the destination needs next.
  3. An outstanding issue that blocks nothing.
  The board is the open `source: huggorm` issues, minus `user-initiated` and `off-main`. nixidae/nixidae#867 is the standing codegen review and never closes: a review pass is a comment there, each finding its own issue.
- Correctness against Nix: read Nix's source when unsure; never guess. A binding is never more permissive than the C++ it binds. Prove a gate by breaking it.
- No hand-written C++ mapping. `packages/huggorm-decl/src/huggorm_decl/decl/` is the source; the nanobind C++, wire policy, sync and async APIs, stubs and enums are emitted. A mapping is any C++ saying "this Python name means that C++ call" (accessor, constructor, type test, enum table, conversion): banned however small; teach the declaration instead. A helper is infrastructure generated code calls (a GC root over a foreign collector, thread registration, an owner whose member order is the fact): allowed with no ask; the commit says what it does and why a declaration cannot carry it. Tests: who calls it (a Python name resolving to it makes it a mapping), and could a declaration say it. Best helpers are what the emitter binds to: a table, a symbol, a slot. Ask when it is a design choice (ownership, threading, lifetime).
- Maintainability: one source, many outputs; derive, do not restate. When correctness and no-mapping conflict, correctness wins and the conflict is an issue.
- anyio everywhere (maintainer, 2026-09-05), task groups wherever a task starts. One measured exception: the emitted runtime's thread bridge (`huggorm_gen/payload/_runtime.py`) runs each call on a named thread it owns (`_Home`, `_Pool`), and that thread settles the call with one `loop.call_soon_threadsafe`, because `anyio.to_thread.run_sync` runs on a shared churning pool that cannot name a thread, and an `EvalState` is affine to one thread; `_refuse_foreign` compares executor identity (nixidae/nixidae#572). One wake per call: 42 µs to 21 µs for an async `get` (nixidae/nixidae#1556). Anything new that needs a thread asks first.
- Speed is not a goal yet. Fix a pathology when found; never trade a derived mapping for a hand-written fast one.

### Building

- `nix build --file . checks.lint-types`: `internal.check` (ruff, zuban, clang -Werror, every pin) in the sandbox; CI's `check` job.
- Cheap first: `nix build --file . internal.bindings-src` (seconds, 124 KB) before `packages.huggorm-bindings` (minutes, 3.3 MB). Prove most emitter changes by diffing the emitted C++ against the previous store path; compile only when the C++ changed shape. Exception: what nanobind resolves at compile or run time; a missing type_caster emits and compiles fine and fails a gate later (nixidae/nixidae#604). Dead outputs filled the disk before (nixidae/nixidae#599, #605).
- The build's reports (`hand-written C++ in cpp/: N lines`, the orphan list) are in the derivation log, not the terminal; a cached build prints nothing. `nix build --file . internal.bindings-src --no-link --json`, then `nix log <drvPath>`. `--json` with `--print-out-paths` prints two documents. Claimed absent three times and present every time (nixidae/nixidae#628).
- `nix/versions.nix` lists the Nix lanes and every patch; each patch file starts with its reason and measurement.
- Scratch files go in `huggorm/.scratchpad` (gitignored).
- Unsure of a dependency's API: read its source, `nix build --no-link --print-out-paths --file . internal.pkgs.<package>.src`.
- History: `tasks/NNN` in a commit message is old huggorm#N, for N up to 105; nixidae/nixidae#643 holds the old board.

### How the codegen works

Declarations are in `packages/huggorm-decl/src/huggorm_decl/decl/`, one file per Nix class, named after its header. `read.py` reads each twice: it imports it (Python resolves any `NIX_VERSION` branch) and parses it with `ast.parse` for what the import drops. No body runs, so C++ in a body is dead text the reader lifts out. `ir.py` resolves that into the typed model; the emitters write the nanobind C++, stubs, enum modules and every Python surface from it.

## modiff

A Textual TUI on huggorm: edit a module configuration (NixOS, home-manager, easykubenix, any `evalModules`), see the options each edit changes and the derivations it rebuilds. `README.md` has the keys and the shapes it was measured on.

### Gates and commands

Run from `modiff/`: `nix-shell --run 'pytest; ruff check; ruff format --check; zuban mypy'`; sandboxed, `nix build --file . checks.pytest checks.lint checks.format checks.types` (what CI builds). `nix-shell --argstr lane determinate` evaluates with Determinate Nix.

### Rules

- The walk compares only what the base evaluated. Nothing modiff does may force a base value: `count_forced` of the base stays constant through every action (`tests/test_engine.py`, the widening tests).
- Textual draws on stderr: never pipe the TUI or send its stderr to `/dev/null`. Drive it in a pymux pane; read it by image.

## pynix

### Gates and commands

Run from `pynix/`, in its dev shell.

- `timeout 1200 pytest`: every suite (`testpaths` in `pytest.ini`). `pytest tests` is the self-checks and static gates alone.
- Coverage: `timeout 1200 pytest --cov --cov-report=term-missing --cov-report=`. A spawned interpreter takes part through `pynix_testing`'s `sitecustomize.py`. pytest-agent writes the ~88-line table to `.pytest-agent/runs-NNNN/reports.txt` and prints only the total; read that file, or pass `--agent-max-summary-lines=0`. Never re-run with another reporter.
- `zuban mypy --python-executable "$(command -v python)"` from each `mypy.ini`'s directory (`checks.types` runs them all). `ruff check --fix`. `ruff check --config ruff-strict.toml --fix`: zero findings; a new one is the change's. Never `--unsafe-fixes`.
- As CI runs them, in the sandbox: `nix build --file . --no-link --keep-going checks.lint checks.lint-strict checks.format checks.types checks.shell checks.test-support checks.libpynix checks.pynix-isolated checks.completions`.
- A CI suite by hand: `nix build --file . internal.ciSteps.<lane> --out-link result`, then `./result/bin/pynix-ci suite`.
- A different Nix version: `nix develop --file . lanes.<version>.shell`. `supportedNixFloor` in `default.nix` is the oldest supported Nix (2.34); CI builds 2.34, 2.35 and `git`.
- A Nix source: `nix build --file . internal.pkgs.nixVersions.nix_2_34.src --no-link --print-out-paths`.
- An engine change reaches nothing until the dev shell is rebuilt: it holds a built `huggorm-bindings`. A test that fails locally and passes in CI: check `python -c "import huggorm; print('pure-eval' in huggorm.list_settings())"` (stale: 83 settings, five failures; current: 113).

### CI

- Test workflows: `ci/workflows/{commit,schedule,experiment}.nix`, rendered by nixidae's `ci-workflow-update`. pynix's own repository runs no workflow; nixidae's Pages workflow serves the docs at https://nixidae.org/pynix/.
- A `run:` body is one line with no `${{ ... }}`. No test enforces either on the workflows nixidae renders. The body is a `writeShellApplication` in `ci/steps.nix` (shellcheck reads it, it runs locally against one Nix, `runtimeInputs` names each tool), called as `nix build --file . "$CI_STEP" --out-link result` then `./result/bin/pynix-ci suite`. Values reach a step through `env:`, never an expression in a command.

### Rules

- `pynix` runs on huggorm's public API. A convention a machine can check goes in `tests/meta/`, not in prose.
- No `if TYPE_CHECKING:`: pynix installs deferimport, which makes imports lazy, and the beartype hook (`DEFERIMPORT=eager`) needs every annotation name real. `ruff-strict.toml` bans `typing.TYPE_CHECKING`.
- In an async function, never a blocking call, tests included: `anyio.open_process` for `subprocess`/`os.system` (it pipes stdin, stdout and stderr by default; pass `None` to inherit), `anyio.Path` for path I/O (`.read_text()`, `.exists()`, `.mkdir()`). Pure path manipulation stays `pathlib.Path`. `asyncio.get_running_loop()`, never `get_event_loop()`.
- A command writes its result to stdout and everything else to stderr; stderr stays quiet at the default verbosity (what `nix` prints and no more); a pynix event is a warning, an error, or waits for `--verbosity talkative`. `pynix/tests/test_stderr.py`. In Nix, "stderr" means `nix::Logger` events; they reach pynix as huggorm log records. No separate stderr pipe for them.
- No version branch in library code to keep an old Nix alive; gate the test and name the upstream defect and issue. No gate the floor already answers (`minimum="2.32"` under a 2.34 floor; nixidae/nixidae#161 removed nine). Raise the floor when an old version costs more than it reports; #161 is the model.
- Apache-2.0, every project; each carries a `LICENSE` copy because `license-files` cannot name a path above the source root. No project links Nix: huggorm's bindings do. `huggorm-bindings` ships Nix's `src/nix/get-env.sh`, copied from the Nix source it links. `tests/meta/test_licensing.py`.
- `libpynix/` (nixidae/nixidae#261) depends on `argcomplete` and nothing else: one package for every Nix version. `libpynix.command` is generic; `libpynix.nix_options` names Nix and reads none of its options (reading a target means an evaluator; that cost 101 ms, nixidae/nixidae#158). `pynix._settings` keeps `configured=`; `opt` refuses `required=True` with `configured=True`. `docs/libpynix/index.md` documents it. A completer for the three options waits on a budget (nixidae/nixidae#262). Tests: `timeout 60 pytest libpynix`.
- `pynix-lsp/` (nixidae/nixidae#136) carries `pygls`, `lsprotocol` and `jsonschema`; 349 of 966 modules of `import pynix` were theirs. It imports `pynix._nix_syntax` and `pynix._completion`; pynix knows nothing of it. One name, `pynix-lsp`; no `lsp` subcommand. Tests: `timeout 300 pytest pynix-lsp/tests`.
- The code-review roadmap is nixidae/nixidae#55.

### Tests

pytest-agent starts in an agent harness (it detects `CLAUDECODE`) and writes each test's detail to `.pytest-agent/runs-NNNN/`. It refuses a pipe from its stdout into `head`, `tail`, `grep`, `sed`, `awk` or a renamed grep (exit 2); `tee` and `wc -l` are allowed, and a listing run (`--collect-only`, `--fixtures`) is exempt. Read the failed test's detail file; the last line of `.pytest-agent/history.jsonl` names the run. Load the `pytest-agent` skill (`pytest-agent/SKILL.md`) for `digest` (start here; one `.pytest-agent/` per rootdir), `watch --run <label>`, `history '<test>'`, `rerun`, `--agent-label`, and `agent_notes` / `from pytest_agent import note`.

Choose a test's directory by what it looks at:

| directory | holds |
| --- | --- |
| `tests/meta/` | self-checks: the repository read as text and structure, milliseconds, no Nix, store, subprocess or network |
| `tests/gates/` | CI's static gates run as tools: `xfail(strict=False)` always, skip when the tool is absent; `nix/checks.nix` is the authority |
| `tests/scripts/` | `scripts/` shell run against a bare repo under `tmp_path`: git, a temp dir, nothing else |
| `tests/support/` | scanners for the meta tests; no tests |
| `pynix/tests/` | the CLI, one command per test; `support/` holds the store scenario and helpers |
| `pynix-lsp/tests/` | the language server |
| `pynix/completions/tests/` | completions of the installed `pynix` in fish, bash and zsh on a pty; not in `testpaths`, run by `checks.completions` |
| `libpynix/tests/`, `test-support/tests/` | the command-line layer; the generic helpers |

- Each project has its own `pytest.ini` and rootdir. Plugins register with `-p` in `pytest.ini`, never `pytest_plugins` in a conftest (legal only at the top level).
- Shared layer: `test-support/src/test_support/` (no Nix concept), `pynix-testing` (the beartype hook every suite loads first). Nix fixtures: `huggorm.testing.environment`, `huggorm.testing.settings`. A helper leaves `tests/support/` when a second project needs it. Losing the beartype hook is silent; `pynix/tests/test_beartype_instrumentation.py` notices.
- A helper gets its own test only when its bug makes no other test fail (`hang_report.py`, `subprocess_output.py`).
- Meta test shape, copy `test_suppression_grammar.py`: a guard that the scanner found source (the CI runner works in a store copy), scanner unit tests both ways, then the conformance test naming file and line. Walk the AST, not text. Reuse `iter_python_files`.
- A derived set compared with a declared literal carries the reason beside each entry and asserts both directions, so a stale entry fails.
- A module docstring names a nearby rule the test does not check (ASD-STE100, whether a reason is true).

## nixkube

nixkube injects Nix stores into pods: CSI ephemeral volumes requested through `volumeAttributes` (a store path under the system's name, `flakeRef`, `nixExpr`), and NRI hooks driven by pod annotations. A node DaemonSet runs both; a cache StatefulSet coordinates builds and substitution; builder pods are optional. CSI driver name: `nixkube`.

### Gates and commands

Run from `nixkube/`.

- Before committing (CI's `check` job): `nix run --file . internal.treefmt` and `nix build --file ./checks.nix all`. treefmt from the nixidae root formats the whole monorepo.
- Fast loop: `nix develop --file shell.nix --command nixkube-unit-tests [PYTEST ARGS]`: one pytest per suite in `nix/tests.nix`, with that suite's environment. One pytest over two projects' `tests/` fails on collection: each is a package named `tests`.
- Root-only tests: `nix build --file . internal.nixosTests.bind-farm internal.nixosTests.csi-mount-rec internal.nixosTests.farm-builder --no-link`.
- Manifests: `nix build --file . internal.kubenixApply.manifestJSONFile`. Both architectures (needs builders): `nix build --file . internal.push --no-link`. Push to cachix and the registry: `nix run --file . internal.push`.
- The test workflow is `ciTestWorkflows.tests` (`ci/workflows/tests.nix`), rendered to `.github/workflows/nixkube-tests.yml` by nixidae's `ci-workflow-update`.

### CI

`nixkube-tests.yml`: `check` (types, eval assertions, `arch-audit`, treefmt); `build-amd64`/`build-arm64` (environments and the nix image, pushed to cachix, native runners only); `build-manifests` (every named store path fetchable, multi-arch index); `test-qemu` (the `nix/uml` node test as a VM on the runner); `test-qemu-ci` and `test-qemu-ci-cache` (`kubenixCI2`/`kubenixCI1` through `kubenixDeploy` on a kubeadm guest, with and without pynixd, running `kubenix/ci/test-workloads.nix`; `ci/test-jobs.nix` says which Jobs must finish; by hand `nix run --file . internal.ciTest.driver -- --out ./out`); three `test-qemu-ci-pynixd-daemonless*` jobs (`ciStoreServer`: pynixd serves the node's store); `tested` (moves the branch `tested` when every test passed on `main`); `release`. Publishing runs from `main` and `nixkube/v<version>` tags only (every source shares one tag namespace). Every test job uploads `--out`.

### Layout

- `environments/{cache,node}`: the two environments, x86_64 and aarch64. `appstarter init` (an initContainer, `pkgs/appstarter`) puts one into the pod's store; `tini -- appstarter run` starts its program from there: `nixkube` on a node, `pynixd-nixkube-central` in the cache. No init system runs.
- `kubenix/`: easykubenix manifests. `options.nix`; `daemonset.nix` (the node); `pynixd.nix` (the cache: StatefulSet `pynixd`, and the builder PodTemplate); `build-pods.nix` (one pod per build); `config.nix` sets the nodes' substituter `ssh-ng://nix@pynixd?priority=20`, which checks signatures; `pynixd.authorizedKeys` (untrusted) and `pynixd.adminKeys` (trusted) are the SSH keys.
- `pkgs/pynixd-nixkube`: the cache's program. pynixd manages the store on the PVC, with no Nix daemon; `builder_manager.py` starts builder Jobs from the PodTemplate and adds each as a store.
- `pkgs/nixkube/src/`: `cli.py` runs `csi/server.py` (grpclib, `csi-proto-python`), `nri/server.py` (ttrpc), the node's store server and the GC loop together; logging from `/etc/nix/logging.json`; `NRI_ENABLED`. Version in `pkgs/nixkube/pyproject.toml`. `niximage.nix` builds the initContainers' Nix image.

### Rules

- structlog: a plain event string plus kwargs, never an f-string or `%` in the event (`logger.info("fetched_packages", count=n)`). `logger.exception` in an `except` that re-raises; `logger.warning(..., exc_info=True)` in one that swallows; `logger.error(..., exc_info=t.exception())` in a callback. Bind per-request context: `structlog.get_logger("nixkube.nri.buildtask").bind(container_id=...)`.
- Code stays approachable to beginners. Comments that earn a line: design choices, protocol requirements (CSI, Kubernetes, Nix), error-handling philosophy (see `NodeUnpublishVolume`), performance reasons, footguns.
- kr8s: `await` the constructor of an object made from a dict (`job = await Job({...})`), or `self.api` raises `RuntimeError`. `Job.get(...)` needs no `api=`.
- Integration tests over unit tests: the code orchestrates Nix, rsync and mount. The vivarium guest tests (`ciTest`, `ciTestCache`, `umlTest`) run a real kubeadm node, locally as in CI. Unit tests for pure logic only.

## pynix-review

What a nixpkgs change rebuilds, layered by depth, with Hydra's build times; for review bots (aid's `prreview`). nixidae/nixidae#1210. A part of pynix, in `pynix/pynix-review/`, exported with it; on huggorm's set, with no pynix project in it.

### Gates and commands

Run from `pynix/pynix-review/`: `nix-shell --run 'python3 -m pytest'`, `ruff check`, `ruff format --check`, `zuban mypy`. From `pynix/`: `nix build --file . pynix-review.checks.{pytest,lint,format,types}`. The shell's `pynix-review` is the working tree, rebuilt on entry.

- A live run: `pynix-review diff --before <dir|tarball URL> --after <...> --attrs FILE [--build-times [--hydra]] [--out DIR]`. stdout: `bundle.json`, or with `--out` the paths of `bundle.json`, `bundle.schema.json`, `changed.dot` and `changed.url` plus the view link (dreampuf.github.io/GraphvizOnline, the DOT percent-encoded in the fragment; the browser renders it and never sends the fragment). `bundle.Bundle` is the contract; a change to its shape bumps `FORMAT`. Tarball URLs, not paths: a tree another process fetched lives in that Nix's git cache, not on disk, and a `dummy://` store cannot read it.
- `pynix-review plan bundle.json [--budget 3600] [--untimed-seconds 60]`: `plan.py`, pure. Picks a set that holds every changed input of its members, so it builds exactly itself, depth by depth and cheapest first within the budget; prints `drv^*` installables.
- `pynix-review build bundle.json [--wall 3600] [--kill-after 5400] [--jobs 8] [--build-timeout S] [--max-silent-time S] [--out DIR] [--print-build-logs]`: builds every changed derivation through the local daemon (which picks the machines), in the planner's order, one call each. Two deadlines: no build starts after `--wall`, and at `--kill-after` running calls are cancelled (huggorm wakes the thread blocked on the daemon socket, nixidae/nixidae#1219, and pynixd stops a build no client waits for); such a build is `stopped`. Nix's `timeout` and `max-silent-time` (`--build-timeout`, `--max-silent-time`, default 0: the daemon's own) bound one build besides, enforced by pynixd: `timed-out`. Both count out of budget, not failed. Exit 0 when builds fail: a failure is a result. stdout: `built.json` (per derivation: a failure's `log_tail` from the store, a success's `outputs`; per run: `unchanged_failures`, the builders outside the bundle that failed, from Nix's error messages, and `unchanged_timeouts`, counted, as Nix's timeout message names no derivation); with `--out`, also `built.schema.json`, `built.dot` and `built.url` (green built, grey cached, red failed, yellow out of budget or timed out; estimate and real time per node), and `built.md`, the report as a GitHub comment (`comment.py`, under the size limit). stderr: Nix's warnings and errors; builder output waits for `--print-build-logs`. A failed build's time is null until pynixd reports it (nixidae/nixidae#1355).
- `--reference https://channels.nixos.org/nixpkgs-unstable/nixexprs.tar.xz` with `--build-times`: a third tree, evaluated alongside the other two, whose builds stand in (`log-lower-bound-nearby`) when the merge base is younger than Hydra's backlog. NixOS/nixpkgs#584702: 0 of 100 timed without it, 70 with it.
- `--gist` on `diff` and `build` (with `--out`, `GITHUB_TOKEN` with the gist scope): the DOT goes to a secret gist and the view link is GraphvizOnline's `?url=` on its raw file, about 230 characters at any graph size. Without it the link carries the DOT and outgrows a GitHub comment past about 200 derivations.
- `pynix-review pr N --out DIR [--repo] [--max-derivations 1000] [--reference URL]` plus `build`'s options (`GITHUB_TOKEN`: GitHub serves artifacts only with one): `github.py` finds the head, the merge base (`compare/<base>...<head>`) and CI's rebuilds, then diffs the two archive tarballs (with `--build-times`, `--reference` the channel by default) and builds. Writes `pr.json`, `bundle/`, `built/`; stdout says what it wrote, or why it `skipped` (no artifact, no rebuild, over `--max-derivations`).
- CI's rebuild list for a PR: `rebuildsByPlatform.<system>` in `changed-paths.json`, the `comparison` artifact of its `PR` workflow run. The run's `diff-<system>` artifact (`.rebuilds`, minus the `.<system>` suffix) lists the same, at 70 times the size.

### Rules

- `graph.py` is pure and holds every rule; `evaluate.py`, `buildtimes.py` and `review.py` are the effects. A new rule gets a hand-built graph in `tests/test_graph.py`, from a shape measured on nixpkgs.
- Async (anyio) end to end; a consumer runs it on its own loop. Each tree gets its own `AsyncEvalState` and `AsyncStore`, and the state shares that store object.
- A fixed-output derivation matches by name and content address, never by `.drv`.
- hydra.nixos.org is shared and backlogged: `--hydra` stays opt-in, `hydra_limit` stays small. cache.nixos.org logs are the default source.
- Tests that evaluate nixpkgs or reach the network carry `@pytest.mark.live`; `pytest.ini` deselects them.

## pynixd

### Gates and commands

Run from `pynixd/`.

```sh
nix build --file . checks.format checks.lint checks.types checks.docs checks.fuse --no-link
nix run --file . internal.tests.guest.driver -- --out ./out
```

- A change to a class, attribute or setting of pynixd also builds nixkube's suite, which uses them: `nix build --file ./checks.nix pynixd-nixkube-tests` from `nixkube/` (types, imports, tests; 20 s). pynixd's own gates do not see a name that only nixkube reads.
- `tests.guest` runs the eight suites (unit, protocol, parity, functional, differential, client, fuse, root) at once, each in a vivarium container guest; `tests/suites.toml` lists them. One suite: `-- --out ./out --only unit` (boots the unit guest alone; MCP `start` with `only = ["unit"]`); `--break-on-failure` keeps the guest up, `vivarium ctl --out ./out exec ...` reaches in. Run it in the background; with the vivarium MCP, `start` with `attr = "internal.tests.guest"` and watch the `monitor` command.
- Slow tests: `tests/slow.toml` lists each test that takes 10 s or more without its set-up, with its seconds. A run of whole suites leaves them out and says how many; `PYNIXD_SLOW=1` in front of the driver command runs them. Before a landing: one full run with `PYNIXD_SLOW=1`. A run that names a test, a file or `-k` leaves none out. A listed test that is gone fails the run (rename both). The daily `guests-*` jobs run `PYNIXD_SLOW=check`, which also fails on a slow test the file lacks: make the test faster first, list it second. One cheap case that guards a real race stays in the default run, named in the file's header. `tests/_conftest/slow.py`.
- Test sets (nixidae/nixidae#1247). Standard: every run, and the daily `pynixd-tests` workflow. Its budget is 300 s of session wall time. Measured 2026-12-28, slow tests in, load 22-58: 338 s (functional 304 s, unit 205 s, root 179 s, parity 93 s, differential 83 s, client 78 s, fuse 55 s, protocol 41 s). One suite, slow tests out, load 2-23: functional 215 s, unit 99 s, root 39 s, differential 27 s. The daily jobs (`guests-*`, `apart` in `ci/workflows/guest.nix`) give functional, root and unit a runner each, and leave out `tests/root/test_build_vm_users.py`: a VM in a runner's VM starves its guest (nixidae/nixidae#2503). A test that pushes the session past the budget gets `@pytest.mark.extended` and `extended = true` on its suite in `tests/suites.toml`; `tests/unit/test_extended_set.py` checks the two agree. Extended: `nix run --file . internal.tests.guest-extended.driver -- --out ./out`, and the nightly `pynixd-extended` workflow (`ci/workflows/extended.nix`), which also runs the upgrade, provisioning, busy-machine and PostgreSQL tests. One of its jobs for one commit, with no run on this host: `nix run --file . ci-cli -- run pynixd-extended --rev REV --select upgrade` from the nixidae root. A change to placement, goals, the start or the hand-over passes `upgrade` before it lands. Its client run (nixidae/nixidae#1249) runs again in a guest per lane that `lanes` in `tests/suites.toml` names (`<suite>-<lane>`, at once). A lane needs its `nix daemon` in `laneNix` (`default.nix`); the workflow runs each in `internal.laneShells.<lane>`.
- Never the suites with host pytest: it reads the host's config (`use-cgroups` killed every managed nix-daemon on one host; functional and differential errored, wirelog tests waited out 30 s). If anyway, one pytest process at a time: functional tests share store paths, sockets and `/tmp/pynixd-stores`.
- `checks.*` are gates; `nix run --file . internal.fix` is the rewriter, never a gate.
- The driver is the verdict. Never `nix build` `internal.tests.guest`: that nests the suites' own builds in a container guest in a Nix build, three levels, and Nix gives a uid-range build no cgroup controllers (nixidae/nixidae#1119).
- Evidence: the driver's `--out` holds `phases.json`, `junit.xml`, `events.jsonl`, `artifacts/<suite>/`, each guest's process census. `jq -c 'select(.kind == "case" and .data.outcome == "failed") | .text' ./out/events.jsonl`.

### Guest tests

Phases: per suite `prepare-<suite>` in that suite's guest, then the suite; the suites run at once; then `leaks` (runs after a failure too; fails on a daemon that outlived its suite, which found nixidae/nixidae#426). `tests/guest/` holds `prepare.py` and `leaks.py`; `tests/derivations/guest/` declares them, and each suite through vivarium's `suites` recipe. `-- -k name` selects inside every suite (pair it with `--only`); the knobs are `PYNIXD_GUEST_BACKEND`, `PYNIXD_STORE_DATABASE`, `PYNIXD_LOOP_AUDIT`, `PYNIXD_SLOW`, `PYNIXD_NATIVE` (`0`: without `pynixd_native`) and `PYNIXD_PROFILE` (`1`: pyinstrument on every test, which makes the tests three times as slow). Evidence goes to `/artifacts` (`$PYNIXD_TEST_LOG_DIR`); `/tmp` dies with the guest. Suites run as `tester` through the guest's daemon. The root suite runs in four workers: each has its own directory, build group, uids and `nix.conf` (`tests/root/_own.py`, the `own_build_group` fixture). A root test that starts a daemon or a build takes its group and ids from there, never `nixbld`: Nix kills every process of a build user, also another worker's. A flush in a suite's guest does not reach the disk (`vivarium.diskFlush`); a guest that measures the disk sets it to true.

### Architecture

Protocol support: clients, builder stores and local stores >= 1.35 (`MINIMUM_PROTOCOL`: Lix and nixbuild.net speak 1.35; untested, guests run Nix >= 2.34, `supportedNixFloor`). No legacy below it. pynixd advertises 1.38 and translates.

`docs/architecture/` follows a request, for a reader new to Nix; `docs/architecture.md` is the map, and `tests/unit/test_architecture_doc.py` holds its names. In short:

1. `DaemonProxy.dispatch` (`proxy.py`) looks an operation up in `HANDLER_REGISTRY` (`handlers/`: what needs the session: roots, writes, builds, admin), else in `WIRE_REGISTRY` (request and response types), which `DaemonProxy.execute` gives to the local store.
2. The local store is one of two (`LocalSocketStoreSpec.owned`). Managed (`managed`, or any store not at `/`): an `EngineStore`, and pynixd is the whole daemon. A relay (the default at `/`): a `LocalStore`, a client that sends every store operation to the Nix daemon and reads no database.
3. `EngineStore.execute` runs the engine's method for the operation (`OWNED`, `EXTENDED`); `DaemonStore.call` sends the request over the wire: pooling, handshake. A store with no daemon answers it with `NoDaemonError`.

Builds: goals (`goals/`) → `BuildQueue` → `Scheduler` → `execution.py`. The queue holds one build whatever number of clients wait for it, and ends one no client waits for; outputs are pulled into the local store.

### Rules

- Logs stream to the client as read (`LogSink`), never buffered: buffering a substituting `QueryValidPaths` grew pynixd to 10.4 GB (nixidae/nixidae#507). Keep messages only with `keep_logs=True`, only the kinds needed. The terminating `LogError` is never streamed.
- pynixd runs without its own Rust (maintainer, 2026-12-31): each function of `pynixd_native` lands with a Python path that does the same and a test that compares the two (`tests/unit/test_native_counterparts.py`). A native library of others is fine. Proof for all of it: a guest run with `PYNIXD_NATIVE=0`. Exceptions: `pynixd-launcher`, whose container has no Python, and `pynixd-agent`, without which pynixd reads the same files over SFTP.
- Sub-operations suppress intermediate `STDERR_LAST` (`suppress_last`).
- Trust: `Role.ADMIN` trusted, `Role.USER` untrusted (`pynixd/trust.py`, nixidae/nixidae#525). Security review of pynixd: read `docs/trust.md` first (roles, walls, decisions that are no finding); a change to one of these changes that page in the same commit. Upstream connections are root's, so pynixd applies each untrusted-user rule in the op's handler, with Nix's message at Nix's point. An error before `startWork` closes the session (`ClosingError`); one after does not. Never a silent success for a refused op. `execute` always performs the upstream operation.
- HTTP cache: a NAR transfer that fails after `200 OK` closes the connection; no full buffering.
- Nix's own tables (maintainer, 2026-12-28): on SQLite, pynixd never changes them. No column, index, trigger or constraint of ours, and no foreign key from our tables to them; only Nix's own migrations, as Nix runs them. On PostgreSQL, where pynixd is the only program, they stay structurally equivalent: same tables, columns and meaning; types may be native (`postgres_schema.py`). What pynixd wants to know beyond Nix goes into tables of its own, prefix `Pynixd` (`db_migrations.py`).
- Types: `if TYPE_CHECKING:` for cross-module imports, runtime imports never after it. Concurrency: `Server` owns a task group (`async with Server(...)`), `Server._spawn(fn, *args)` starts into it, `Server.start()` alone cannot run loops. A loop catches what it expects; an unexpected error ends the daemon and systemd restarts it. Unstructured sites are rare: `loop.call_later` for write lingering, asyncssh. `time.monotonic()`, not `loop.time()`. Concurrent results in a test: `tests/_conftest/all_of.py`.
- `tests/client` drives `nix daemon` and pynixd through huggorm's `AsyncStore` (Nix's own client code) with hypothesis-generated operations, and compares each result or error (`tests/client/ops.py`). An operation the binding has, and the suite lacks, goes in `ops.py` as a `Query` or an op class. A divergence where pynixd is better gets a marker and its own test, never a looser comparison.
- `docs/glossary.md` defines Nix and pynixd terms; extend it with each new pattern or term.

### Divergence markers

Matching `nix-daemon` byte for byte is a measure, not the goal. Every divergence gets a verdict, and "pynixd is right" is one.

Standing rule (maintainer, 2026-11-09): where pynixd can do better than Nix, it does, and tags it with one of the markers below. Copying a Nix weakness is never the default. Parity holds where Nix is right. An improvement the maintainer defers becomes an issue (nixidae/nixidae#1257: store health remembered across clients, where Nix forgets it per worker).

| Verdict | Marker |
| --- | --- |
| Nix is wrong; pynixd copies it, or answers correctly | `NIX-DEFECT (#23):` (nixidae/nixidae#412) |
| Nix is right; pynixd answers differently on purpose | `NIX-DEVIATION (#27):` (nixidae/nixidae#416) |

- `NIX-DEFECT`: the Nix mechanism with file and line in back quotes; what it gets wrong; what pynixd could do instead; why pynixd still copies it or how it deviates, naming the defect's report.
- `NIX-DEVIATION`: the Nix mechanism with file and line; what pynixd does; why it is worth the cost; what to measure to reverse it.
- A divergence that makes pynixd better stays. It is complete with a measurement, a marker, a pytest, and an `EXEMPTIONS` entry in `wirelog/diff.py`. Scope the exemption: one on `response.will_build` covers seven differences of nixidae/nixidae#415 and hides an eighth with another cause (nixidae/nixidae#241).
- No "Nix-correct mode" against a "correct-result mode": the parity run proves one. A flag is scoped to one measured entry.
- A correction from the Nix functional suite is complete when a pytest here asserts the same thing, its docstring naming the suite's file and line. Copy: `tests/unit/test_build_log_replay.py` (`build.sh:167`), `test_derived_path.py` (`build.sh:91`), `test_build_paths_goals.py` (`build.sh:8`), `test_keep_going_and_max_jobs.py` (`build.sh:247`, `:269`), `test_dispatch_order.py` (`build.sh:167`, `:176`), `test_ensure_child_logs.py` (`build.sh:167`), `tests/parity/test_wire_parity.py` (`build.sh:91`).

### Tests

- `tests/functional/` end-to-end, `tests/benchmark/`.
- Test stores use `STORE_PREFIX` (`/tmp/pynixd-stores`, plus the xdist worker; `tests/_conftest/constants.py`); clean with `rmtree_robust_glob(f"{STORE_PREFIX}*")` in an autouse fixture. Few tests touch the root store.
- `run_subproc(cmd, ...)` (`tests/_conftest/helpers.py`) streams through structlog, sets `NIX_SSHOPTS`, raises on an exit code other than `expected_retcode` (0; `None` for any), and returns `(rc, stdout, stderr, both)`. The Nix binary: `NIX_BIN` of `tests/_conftest/config.py`.
- Simple, explicit tests; commands as plain lists. Never `@pytest.mark.asyncio`: the conftest wraps every `async def` test in `anyio.fail_after`. The configured 120 s timeout per test is enough.

## vivarium

Commands run from `vivarium/`. `README.md` explains the pieces; `docs/guides/` is the user guide and stays true when a command, flag or printed line changes. `docs/architecture/` is how the code works (graph nodes name a file and symbol; `checks.docs` fails on a dead one) and stays true when a step moves. `docs/design/runner.md` is the design.

### Rules

- Every test runs with plain Nix, in the sandbox and out of it: `nix build --file . <test>` and `nix run --file . <test>.driver`. The runner (`vivarium-runner`, in each spec) never evaluates. Anything else may use vivarium's own programs, as long as a Nix-compatible CLI wraps them.
- The `vivarium` CLI is built on huggorm (`pkgs/vivarium-eval`). Impure runs evaluate in-process through it, so it can evaluate a run again, switch a guest and reload a live run. This is the base for agent troubleshooting workflows on impure runs. Prefer a huggorm solution over one that shells out to `nix`.
- A guest function, not a command. A phase, recipe or helper does a common task through `vm.units`, `vm.files`, `vm.net`, `vm.proc`, `vm.memory`, `vm.screen`, `vm.touch`, `vm.mouse`, `vm.motion` or `vm.battery` (`vivarium_runner/guest/`; `docs/python-api.md` lists them), not through `succeed("systemctl ...")`, `cat`, `test -e`, `curl`, `kill`, `ip ... | grep` or `ping`. On the host: a library (psutil, kr8s, anyio, pathlib, `socket`), not a subprocess whose output is parsed.
  - No function for it: add one when the output would be parsed, or when a second script wants it. It goes in the group it is about, answered by the agent (`vivarium_agent`) and typed in `channel.py`, with a case in `checks.guest-api`; a new subject is a new group. `Machine` itself holds the guest's life, `succeed`/`execute`/`fail` and `until`, no new task.
  - Still a command: the program is the thing under test (`swanctl`, `vtysh`, `nft`, `kubectl`, a login shell); or it runs once for its exit code and nobody else needs it. A function may run a program itself (`ping`, `ip -json`).
  - A library the agent imports costs every guest's boot. Measure first: pyroute2 was 185 ms of CPU against a 400 ms dinix boot (nixidae/nixidae#2044).
  - The flat names (`vm.wait_for_unit`, `vm.read_text`, ...) are deprecated forwards; never in new code (nixidae/nixidae#2204).
- Python, not bash. A new or touched check body is a script in `tests/checks/` on the shared `harness.py`, and the Nix builder only calls it. A bash body that a change touches moves to Python in that change. Bash needs a strong reason, such as the busybox `/init` of a guest with no Python.

### Structure

- `mkTest` is the one function: guests plus named phases ordered in Nix, with `.driver`, `.driverDebug`, `.driverInteractive`. `fromNixosTest` (`nixos-test.nix`) maps a nixos-test spec onto it.
- `pkgs/vivarium-runner` is the mechanism (guests, backends, agent channel, and `run.Run`: a run's guests on their segments, booted with what they `require`, instances, teardown) with no opinion on sequence; `pkgs/vivarium` owns the sequence (a `Session` driven a step at a time; `vivarium run` is one linear drive). Teardown is never automatic, and nothing per-run is a module global.
- Logic: pure functions in `pkgs/vivarium/vivarium/phases.py`, tested without a guest. Effects: `session.py`. `checks.phase-rules` caught the driver ignoring a correct phase-skip answer.
- The repo is a library. A test script belongs in the project it tests (`(import sources.vivarium { inherit pkgs sources; }).lib.mkTest { ... phases.check = { script = ./tests/vivarium/check.py; after = [ "boot" ]; }; }`). `tests/` here is for vivarium's own facilities: a check is `tests/<name>/default.nix`, a function of the names `tests/default.nix` passes (found by directory, no list to extend). A helper a second script wants goes in a group of guest functions (Rules, above). Type-check scripts with `vivarium.typeCheck { name; scripts; }` (zuban strict; an unannotated script does not build).
- Workflows: `ci/workflows.nix`, rendered by nixidae's `ci-workflow-update`.

### Running

- By name: `vivarium run checks.pytest-phase --out ./out -- -k hostname` (or `nix run --file . packages.vivarium -- run ...`); `--until-pause` runs it detached (output in `<out>/run.log`) and exits at the first pause or the verdict with the monitor's codes; `vivarium phases checks.recipes`. An environment: `vivarium up <attr>` (`run --hold` detached; exits 0 at `ready` with `access.json` on stdout; named by the test's `name` or `--name`, in `<platformdirs state>/vivarium/envs/<name>`; `--out O` instead; `--daemonize`: a transient systemd user unit `vivarium-NAME.service`, `vivarium_eval/daemon.py`), `vivarium ps`, `vivarium down NAME`, `vivarium rm NAME`, `vivarium clean`, `vivarium shell NAME [-- CMD]` / `vivarium env NAME` (a phase's `vms.export` variables, asked of the live run: `ctl env`; `ALL_PROXY` is the session's split proxy on the host, lab traffic to the router's, the rest direct; `unproxy` for nix), `vivarium logs NAME|OUT [-g -u -k --grep -n -f]` (`vivarium/logs.py`, also in the runner's CLI); the way in is `<out>/access.json`, `ssh_config` and `access/` (`docs/guides/environments.md`). The `vivarium` CLI is built on huggorm (`pkgs/vivarium-eval`), evaluates impurely, builds `.driver` and steps into a check's `.session`. Not a CI check. Tests: `nix build --file . packages.vivarium-eval.tests`.
- Do not iterate by editing a phase and re-running. Pause and send Python: `nix run --file . mine.driver -- --out ./o --break check &`, then `vivarium ctl --out ./o` with `state`, `exec '<python>'` (top-level await; `session`, `vms`, each guest, `anyio` in scope; names persist), `exec - < file`, `inject ./scratch.py` (`--reload ./lib` reads edited helpers again), `pytest ./tests/x -- -k y`, `run <phase>`, `continue` (`--wait`: until the next pause or the verdict, monitor's exit codes), `stop` (guests down, exit 5, verdict `stopped`), `watch` (the channel events, one JSON line each, to the end), `segment NAME [cut|restore [MEMBER]|capture|end-capture]` (any time), `env` (the exported variables as JSON, any time). `state` names the pause reason and each failed phase's error; `ctl --json` prints the reply as JSON. `exec`, `inject`, `state` and `stop` also work while phases run; `pytest`, `run` and `continue` need a pause. `exec` and `inject` print output as it comes, `pytest` a line per case as it ends. By-hand pytest cases are `case` events with `data.by_hand`, outside `status` and `junit.xml`. The socket is `control.sock` (0600) in the run's runtime directory (`vivarium/places.py`: `$XDG_RUNTIME_DIR/vivarium/runs/<key>`), absent in a sandboxed check (`--no-control`); `places.socket(out, name)` finds it. `vivarium/control.py`; `checks.breakpoint`.
- `--kernel [GUEST=]PATH` boots your own kernel in one guest, or in every guest not named (`make ARCH=um` linux, a bzImage with virtio for QEMU, `vmlinux` for krun; a container guest refuses it), by hand only; `checks.kernel-override`. Incremental kernel: `pynix build --file . --attr internal.umlKernelCcache --namespaced --sandbox-path /ccache=$HOME/.cache/uml-ccache` (122 s cold, 31 s after a one-line change). Traps: ccache on the config derivation breaks `.config`; `buildFlags` carry their own `CC=`; `env` does not export under structured attrs.
- Always tee a build to a log; boot output is long. `grep '\[test\]'` shows what a test did; every console line is prefixed `[<machine>]`.

### The MCP server

`.mcp.json` registers `vivarium-mcp` as `vivarium`: `start`, `attach`, `state`, `exec`, `inject`, `run_pytest`, `run_phase`, `resume`, `segment`, `switch`, `reload`, `screenshot`, `tap`, `swipe`, `click`, `stop`, `events`, `runs`.

- Two `.mcp.json`: the root one (any session in nixidae) and `vivarium/.mcp.json`. Both `nix run` `packages.vivarium-mcp` from the working tree; `/mcp` reconnect picks up an edit. A user-scope `vivarium` server (croshome) loses to them by name.
- `packages.vivarium`: `vivarium` (the huggorm CLI, `vivarium --help`; on PATH in the pynixd, nixkube and easykubenix dev shells), `vivarium-mcp`, the agent skill `vivarium/skill/vivarium/SKILL.md` at `share/skills/vivarium/vivarium`, and the Claude Code mod `vivarium/claude-plugin` (plugin `vivarium-runs`) at `share/claude-plugins/vivarium-runs` (a pane per run; `claude plugin test`/`validate` on the folder, `claude --plugin-dir` to try it). Keep the skill true when a command, flag or printed line changes, as `docs/guides/`.
- `screenshot` returns image content (FastMCP `structured_output=False`) and its `view`. `tap`, `swipe` and `click` take coordinates in that image with the `view` (`vivarium_runner/picture.py`) and return the next image; the rest is `exec` with `vm.screen` and `vm.touch` (`vivarium.display`, QEMU only; `checks.screen`, `checks.touch`).
- `reload` runs `vivarium reload`: host eval and build of the session (`.driver`, so the type check, then `.spec`), then `Op.RELOAD` with the spec path. The paused run swaps its phases (`phases.reloaded`), refuses a changed `machines`, `templates` or `segments`.
- `switch` runs `vivarium switch`: host eval of the session plus one module on one node, `Machine.add_closure`, `switch_to(<path>)`. A container guest takes late paths through `crun_launch attach`.
- A run started by `start` is a child with `--break-on-failure`: MCP's stdio is the server's stdout.
- Channel events (`failed|paused|ready|finished|exited`) reach Claude only when started with `claude --dangerously-load-development-channels server:vivarium`. Without it, `start` returns `monitor`, a `vivarium monitor --quiet` command line: prints a pause, a failure and the verdict, exits 4 at a pause (re-arm after `resume`). `monitor_all` drops `--quiet` and adds `--through-pauses`.
- `vivarium monitor <out|run id>` waits for a run that has not started (`--wait`, 1800 s; for a `vivarium run` it prints each build from `<out>/build.jsonl` and exits 2 with the error if the evaluation or build fails), replays, then follows (`--json` for JSONL); exits 0 passed, 1 failed, 2 no verdict, 3 no run, 4 paused (`--through-pauses` goes on), 5 stopped, 6 ready, 7 refused, 8 timed out (`vivarium/exits.py`; `docs/run-output.md` has the table). It reads `watch` on `control.sock` (`vivarium/feed.py`); a run with none (`--no-control`, an older runner) it follows through `events.jsonl`. `vivarium/monitor.py`.
- A limit for the whole run: the test's `timeout`, `--timeout`, `VIVARIUM_TIMEOUT` (sandboxed); pauses do not count. `vivarium/limit.py`: the loop stops the run, and a watchdog thread ends the process when the loop hangs. `checks.run-limit`.
- `.unsandboxed` (nixidae/nixidae#2360): the same check with `__noChroot`, for a builder that offers the feature `unsandboxed`; UML, QEMU, krun; limit 3600 s by default. The build's user is one id, maybe with no name. The caller's machine builds the check itself, so `nix/verdict.py` writes only links, and nothing else may build on the `.attempt`. `checks.unsandboxed`. This host refuses the feature: to try one here, `overrideAttrs` the attempt's `requiredSystemFeatures` in a scratch file.
- `VIVARIUM_REPEAT=<new value>` makes the same check a new build, for a second measurement. `VIVARIUM_FEATURES=a,b` adds features to each attempt and drops its `preferLocalBuild`: the way to a builder pool. Both in `fromCaller` (`lib.nix`).
- Every run with a control socket prints `commands()` at start and each pause. `checks.copy-commands`; `internal.mcp-check` drives the server over raw JSON-RPC.

### Evidence

- A test derivation never fails: `<test>.attempt` writes `status`, `<test>` reads it. A failed run is a kept output: `ls "$(nix eval --raw --file . checks.artifacts.attempt)"` (`status log report.json artifacts/`); a pass links the same into `result/`.
- `events.jsonl`: every event carries `machine`, `phase`, `seconds`; ask with `jq`, not a regex. `console/<guest>.log` per guest; `log` unfiltered.
- Each guest's journal streams as `journal` events (`data.unit`, `data.identifier`, `data.priority`) through `/artifacts/journal.jsonl`; hostfs and virtiofs are write-through, so a SIGKILLed guest keeps what it logged (`stream`).
- `/artifacts` in the guest is a host directory (`vms.artifacts / "<node>"`); put junit, logs and `ps` snapshots there, not through `succeed`.
- `await vm.proc.find()`, `await vm.proc.count("nix-daemon")` read `/proc` through the agent.
- Never `print` in the runner (ruff T201): `Session.emit` is the one way in, and a recipe says progress about a guest with `vm.say(...)`, which carries the guest's name. A phase script may print. `-vv` shows consoles; a failed phase replays the last 20 lines of each guest.
- `report.json`: `total_seconds`, `boot_seconds`, `waiting_seconds`, `.slowest`, `.by_command`. A `wait` step contains its `rpc` steps; never sum them. `Machine._ask` is the one choke point. Never guess at slowness or add timing prints.

### Phases

- A pytest phase: `phases.cases = { pytest.tests = ./tests/guest; after = [ "boot" ]; }`. Guests are fixtures by name, `vms` is all; tests may be `async def`. pytest runs in a worker thread, async goes back through a portal. An async generator fixture's setup and teardown are two portal calls: no task group across its `yield`. `vivarium/pytest_plugin.py`; `pytest-phase`.
- A suite inside a guest writes JUnit to `/artifacts/junit/*.xml`; each test becomes a `case` event. `vms.phase` names the phase; `vms.shared` survives across phases (`checks.guest-suites`).
- `phases.<name>.nodes = [ ... ]` declares a phase's guests (empty is all). Phases whose guests do not overlap run at once. `vms` holds only the declared guests. Attribution is by guest, prints through a context variable; `settle`, the JUnit import and the console replay take the phase's guests, never all. A pytest phase holds every guest. A breakpoint or failure stops new phases. `vivarium run --serial`. `phases.ready`/`launchable`, `driver._schedule`; `checks.parallel`.

### Backends

- `vivarium.backend`: `uml`, `qemu`, `krun` or `container`; a node may set its own. Every test carries `.uml`, `.qemu`, `.krun` and `.container`; never add a second attribute. A test script and a node config never know the backend; differences go in `modules/qemu.nix` (krun's under `krun`) or `vivarium_runner/backends/`. Mixed runs: `checks.mixed`, by hand.
- After touching `machine.py`, `net.py` or `forward.py`: `nix build .#lan .#lan.qemu`. Segment wiring also runs `segments`. `.#lan.qemu` needs `/dev/kvm`.
- QEMU guests get `-cpu host` minus `vmx`/`svm`; `vivarium.nestedVirtualization = true` passes it (`nested`, by hand).
- `container` (nixidae/nixidae#530): crun, no kernel. By hand: a user namespace, 65536 subordinate ids with working `newuidmap`/`newgidmap`, a delegable cgroup; `container.probe()` names what is missing; `container-probe` / `container-probe-lan` fail in seconds in the sandbox. Sandboxed (`checks.container`): a daemon with `uid-range` (CI: ghanix `nix.install.uidRange`). The store is an rbind; the launcher mounts the cgroup2 crun wants (`_ensure_cgroup2`); seccomp refuses setuid, so suid-sgid-wrappers are skipped. Without a writable cgroup the launcher runs under `systemd-run --user --scope -p Delegate=yes`.
- `modules/container.nix`: `boot.isContainer`, an overlay over the host's `/nix/store` (all of `/nix` fails with EINVAL unprivileged). LAN: `crun_launch link` (`container-lan`), a veth pair whose outer end the relay reads through AF_PACKET in a network namespace of its own; no /dev/net/tun. Offloads go off on the guest end: a partial checksum stops TCP. Uplink: the relay as `vec0`, reaching the egress over two unix sockets in `/run/host/agent`; `/sys` read-only so udevd stays off. Agent on `unix:/run/host/agent/sock`. `crun_launch` relays the console pty; EIO is systemd reopening the console.
- Lifetime chain: runner → launcher → crun, link relay (`die_with_parent`) → init (`setpriv --pdeathsig KILL`). SIGKILL of the runner leaves nothing; keep every link.

### Network

- The uplink: a NixOS guest's relay over vsock to an egress on the host; a guest that is not NixOS sits behind the run's router (`router.enable = false` with one is an evaluation error). The runner binds each `vivarium.inbound` port and hands it to the egress, which takes new ones at run time.
- `nix build .#iperf` lies under host load (1.9 vs 4.4 Gbit/s) and outside a fresh netns (`net.unix.max_dgram_qlen`); compare back to back, under `unshare -rn`.

### Kubernetes test

`.#k8s` is three guests and ~5 GB RAM: for CI. Iterate with `.#check-k8s-images .#check-k8s-config` (seconds) and `.#containerd` (one guest, ~2 min); CI runs `test-k8s` after `test-containerd`. Build without running: `nix build .#k8s.spec`.

- Images are symlinks into `/nix/store`. A pod gets the store as a `hostPath` volume that it declares; kubeadm patches the static pods and CoreDNS, `bring_up` patches kube-proxy. Never containerd's `base_runtime_spec`: it gives the store to every pod, so a test of nixkube passes with nixkube off. The pod sandbox gets no volume, so `pause` is built with its closure.
- Add an image through `imageSpecs` (`modules/k8s-images.nix`).
- Container kernel options: `containerConfig` in `pkgs/uml-kernel/default.nix`; `ignoreConfigErrors` drops unknown or unmet options silently. Check: `grep -E '^CONFIG_(NF_|IP_NF_|VETH|BRIDGE)' "$(nix build --no-link --print-out-paths .#umlKernel)/config"`.

### Traps

- A guest agent failure surfaces as an exception from `vm.execute`; the traceback is in `await vm.units.journal("vivarium-agent")`.
- `vivarium.memory` below ~192M runs the guest out of memory. The agent sets its OOM score to -1000 (a container guest refuses it) and starts each command at 0, so a command or a service dies instead.
- `vivarium.diskFlush` (default false): a guest's `fsync` does not wait for the host's disk, so a guest that measures the disk, or whose host may lose power, sets it to true. A kept store (`vivarium.persist`) always flushes, and makes a UML, krun or container guest flush all. krun on macOS always flushes. `checks.disk-flush{,.uml,.qemu}`, `checks.uml-flush`. `O_SYNC`/`O_DSYNC` files still wait in a container and under `/artifacts` in QEMU and krun, io_uring in a container.
- `vivarium.memory` is a ceiling: guest RAM is a sparse file and freed blocks are punched out. `vm.memory.host_kib()` is the host cost. At 1024M, boot / after reading the closure / after `drop_caches`: UML 149M, 553M, 148M; QEMU 349M, 782M, 404M.
- `vm.memory.shrink("256M")` / `.grow(...)` squeeze the guest; `drop_caches` first and read `.info()`.
- Writes to `/nix/store` in a guest land in a tmpfs overlay and vanish at poweroff, by design.
