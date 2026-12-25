---
name: backlog-triage
description: Check nixidae's old open issues against today's code, and say which are done, wrong or worth doing next. Use when asked to triage the backlog, to clean up old issues, or what to work on next.
---

# Backlog triage

Read `routines/README.md` first: its rules apply. This routine closes nothing by itself.

## 1. List (script)

```console
$ python3 routines/backlog-triage/scripts/backlog.py --limit 40
$ python3 routines/backlog-triage/scripts/backlog.py --source pynixd --limit 40
```

It prints one JSON line for each open issue, the longest untouched first, with *leads*:

- `missing_paths`: files that the issue names and the tree does not have;
- `commits`: commits on `main` that name the issue;
- `closed_refs`: closed issues that it names.

It leaves out pull requests, issues that a person from outside takes part in, and the
labels `user-initiated`, `off-main` and `upstream`.

## 2. Check each issue (small model)

One agent takes at most 10 issues, reads each one with its comments, and looks for the code.
It answers for each point of the issue:

- *stands*: the code still does it. Give `file:line` of today.
- *done*: the code does not do it. Give the commit or the line that shows it.
- *moved*: the code is in another place. Give the place, and judge it there.
- *cannot tell*: say what is missing.

It quotes the line that decides. An answer without a quoted line counts as *cannot tell*.

## 3. Check the answers (strong model)

Read each *done* again, because a wrong one loses a bug. Read a sample of five *stands*.
When more than one of the sample is wrong, do the whole batch again with a stronger model.

A trial gave 14 points of four old issues to a small and to a strong model. Each verdict led to
the same action. But only the strong one saw that a copy had more places than the issue said,
and that some claims were wrong from the start. So trust the small model to sort, and let a
strong one read the code again before anybody changes it.

## 4. Act

- **All points done**: draft the closing comment, with the evidence. Close it when the person
  who started the routine allowed that. Otherwise list it for them.
- **Some points done**: comment which ones stand, with today's lines.
- **Small and clear**: fix it, when code may land.
- **Needs a decision**: write the options into the issue, with a recommendation. Add the
  label `needs decision`.

## 5. Say what is next

End with at most five issues to do next, in order. Name each in words, with the reason in one
line: what goes wrong without it, for whom, and what the fix costs.

## Done when

Each listed issue has a verdict and the record is written.
