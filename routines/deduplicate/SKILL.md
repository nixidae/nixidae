---
name: deduplicate
description: Find copied code in nixidae that must change together, and merge it. Use when asked to deduplicate code, to look for copies that drifted, or to work on the issues about copied code.
---

# Deduplicate

Read `routines/README.md` first: its rules apply.

The aim is less to remember, and not fewer lines. Two pieces of code are copies when a fix
in one must go into the other. Code that only looks the same is not a copy.

## 1. Take what is known

```console
$ gh issue list --repo nixidae/nixidae --search "copied code in:title,body" --limit 50
```

Work on these before you look for more. When all are done, go on.

## 2. Find pairs (script)

`pyedit skill` explains the index, in "Code index". Building it calls a paid model. So
fetch the index that is there, and ask before you build a new one:

```console
$ git fetch origin refs/pyedit/index:refs/pyedit/index
$ pyedit index sql "SELECT ratio(p.a, p.b) * (a.end_line - a.start_line + 1) AS weight,
    a.path, a.name, a.start_line, b.path, b.name, b.start_line
  FROM pairs(0.93) p JOIN chunks a ON a.id = p.a JOIN chunks b ON b.id = p.b
  WHERE a.path NOT LIKE '%test%' AND b.path NOT LIKE '%test%'
    AND a.end_line - a.start_line BETWEEN 7 AND 199
  ORDER BY weight DESC LIMIT 100"
```

Leave out each pair that a record gave the verdict *left*.

## 3. Judge each pair (small model)

Give the agent both texts and their callers. It answers with one word and one sentence:

- *same*: a fix in one must go into the other, and they still agree.
- *drifted*: a fix in one must go into the other, and they do not agree. Name the
  difference, and say which side is right.
- *deliberate*: they differ for a reason. Name it.
- *no copy*: only the shape is the same.

A strong model reads each *same* and *drifted* again. The others get the verdict *left*.

## 4. Merge (strong model)

*Drifted* first: those are bugs, or will be.

1. List each input on which the copies behave differently, before you merge them: a missing
   file, an empty value, a kind of input that only one of them takes. Each difference is a
   fault in one copy or a reason to leave both. For a fault, write a test that fails on the
   wrong side.
2. Choose the place with `docs/placement.md`. A source must not depend on a higher layer.
3. Find what makes both pieces one. A function with a flag for each caller is not that. When
   you find nothing better than a flag, leave the copy and say so.
4. Run the gates of each source that you touched. One commit for each merge. Where the merge
   must change nothing, compare the derivation path or the emitted code before and after:
   the same path is a proof, and costs no build.

## Done when

Each pair has a verdict, and each issue from step 1 has its points merged or left with a
reason. Close an issue through the commit that ends it.
