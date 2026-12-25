---
name: docs-catchup
description: Bring nixidae's documentation up to date with the commits that landed since the last run. Use when asked to catch the docs up, or to check whether recent work left pages wrong or silent.
---

# Docs catch-up

Read `routines/README.md` first: its rules apply. `docs/documentation.md` has the kinds of
pages and the style.

## 1. List what landed (script)

Take the commit from the last record. Without a record, ask from when.

```console
$ python3 routines/docs-catchup/scripts/landed.py COMMIT
```

It prints one JSON line for each commit that touches more than docs, tests and locks:
the commit, its subject, its sources, and the options, class fields and flags that
its diff adds or removes. A setting of pynixd is a class field.

## 2. Sort (small model)

For each commit, one question: **can a person who uses, runs or extends the project see
this change?** An option, a setting, a command, a printed line, a default, a requirement,
an error, a metric and a protocol are visible. A refactoring, a test and a speed-up
usually are not.

Answers: *visible*, *not visible*, *unsure*. Treat *unsure* as visible. Give one agent at
most 40 commits, with their diffs.

## 3. Correct the pages (strong model)

Group the visible commits by subject, not by date: later commits undo earlier ones. For
each subject, give one agent [write.md](write.md), the commits and the pages of that
project.

## 4. Check (strong model, a new agent)

Give the diff of the docs and [check.md](check.md) to an agent that did not write it.
Correct what it finds.

## 5. Gates

```console
$ python3 routines/docs-catchup/scripts/same_code.py main    # text changed, code did not
$ python3 routines/docs-catchup/scripts/dead_names.py SOURCE # docstrings that name nothing
$ nix build --file . SOURCE.docs.default                     # each source you touched
$ nix build --file . checks.docGraphs checks.docExamples
```

`dead_names.py` reports leads: a name from another project is no fault.

No gate checks the names in the tables "Where in the code". Check those of the pages you
touched by hand.

## Done when

Each visible commit has a verdict, the gates pass, and the record is written. The commit
in the record is the newest one that `landed.py` listed.
