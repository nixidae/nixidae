# Read the results

`pr NUMBER --out DIR` writes three things, and prints a JSON object that names each file:

| Path | Holds |
| --- | --- |
| `pr.json` | the pull request: its head, the merge base, and the attributes that CI says it rebuilds |
| `bundle/` | what changed, from `diff` |
| `built/` | what the builds did, from `build` |

`diff --out DIR` and `build --out DIR` write the files of one of the last two into `DIR`
itself. Without `--out`, they print `bundle.json` or `built.json`.

## What changed

| File in `bundle/` | Holds |
| --- | --- |
| `bundle.json` | each changed derivation with its depth, its changed inputs and its time, and the attributes that did not evaluate |
| `bundle.schema.json` | the JSON Schema of that file |
| `changed.dot`, `changed.url` | the graph, and a link that draws it |

## What the builds did

| File in `built/` | Holds |
| --- | --- |
| `built.md` | the report, as a GitHub comment |
| `built.json` | the result of each derivation, and the sums |
| `built.schema.json` | the JSON Schema of that file |
| `built.dot`, `built.url` | the graph with a colour for each result, and a link that draws it |

A build that fails is a result, so the exit status is 0 also then. Read `built.json`. In
`results`, each entry has `ok` and a `status`:

| `status` | Means |
| --- | --- |
| `built` | a builder ran, and succeeded |
| `already-valid`, `substituted` | the store had it, or a cache did |
| `dependency-failed` | another changed derivation that it needs failed, so it did not start |
| `unchanged-input-failed` | an input that the pull request does not touch failed. This is not the fault of the change. `unchanged_failures` names it |
| `out-of-budget` | the time was over before it could start |
| `stopped` | it still ran when the time was over |
| `timed-out` | it ran longer, or was silent longer, than one build may |
| another word | the builder failed, with the word of Nix for it |

For a failed build, `message` is the error in one line and `log_tail` the end of the log.
This prints the failures:

```console
$ jq '.results[] | select(.ok | not) | {drv, status, message}' review/built/built.json
```

## Limit the time

`pr` and `build` take the same options. All are in seconds:

| Option | Default | What it does |
| --- | --- | --- |
| `--wall` | 3600 | No build starts after this time. Those that run go on. |
| `--kill-after` | 5400 | Stops the builds that still run. It cannot be less than `--wall`. |
| `--build-timeout` | 0 | Stops one build after this time. 0 leaves it to the daemon. |
| `--max-silent-time` | 0 | Stops one build that prints nothing for this time. 0 leaves it to the daemon. |

`--jobs` says how many builds run at once, and `pynix-review build --help` lists the rest.

## When `pr` builds nothing

The key `skipped` of the output says why. It is `null` when the builds ran:

- `CI's comparison artifact is missing`: the CI of nixpkgs did not finish for the last
  commit, or GitHub deleted its files. Try again later.
- `CI lists no rebuild`: the change rebuilds nothing on this system.
- `4213 changed derivations, more than 1000`: the change is over `--max-derivations`.
  `bundle/` is there, with everything that changed. Run `pr` again with a higher
  `--max-derivations`, or give `bundle/bundle.json` to `plan` and `build`.
