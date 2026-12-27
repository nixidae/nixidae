---
name: docs-agent-test
description: Test whether an agent can do real tasks with nixidae's published docs alone, and repair the pages where it cannot. Use when asked to test the docs, or after a project's docs changed a lot.
---

# Test the docs with an agent

Read `routines/README.md` first: its rules apply.

A page can be true and still not answer what a reader asks. Here an agent that has only the
docs answers questions of real users. Each miss shows a place where the docs are missing,
unclear or hard to find.

`tasks/<project>.toml` has the questions. For each one, `must` lists the facts that an
answer needs, and `evidence` quotes the code that proves them.

## 1. Check the answers against the code (script)

```console
$ python3 routines/docs-agent-test/scripts/evidence.py
```

It prints each piece of evidence that the code does not have any more. Read the code at that
place, and correct the facts and the evidence before you use the task.

## 2. Get the docs, and only the docs

```console
$ nix build --file . docs.default --out-link site
$ mkdir --parents exam/nixidae.org
$ (cd site && find -L . -name '*.md' -o -name 'llms*.txt') | rsync --copy-links --files-from=- site/ exam/nixidae.org/
$ python3 routines/docs-agent-test/scripts/questions.py pynixd > exam/pynixd.md
```

The folder has no code and no answers.

## 3. Ask (small model)

One new agent for each project. Use the smallest model: what it can do, a stronger one can do
too. Tell it:

- It helps a user with a tool that it does not know. All it has is `nixidae.org/`. It starts
  with `<project>/llms.txt` and may search with `grep`.
- It reads nothing outside that folder and its questions. It does not answer from memory: when
  the docs do not say something, it writes that.
- For each question it writes the answer, the pages that it opened in order, whether the
  answer was easy or hard to find, and what was missing or misleading.

## 4. Mark (strong model)

An answer passes when it has every fact of `must` and says nothing false. Read the notes about
what was hard as well: they name problems on questions that passed.

For each miss, open the page and find the cause:

| Cause | Repair |
| --- | --- |
| The docs do not say it | write it, on the page where the agent looked first |
| Another page says it | link it there, or move it |
| The page says it, and the agent did not see it | name the thing in the heading or the first sentence |
| The docs are wrong | correct them |
| The question or its facts are wrong | correct the task |

Do not write the answer to one question into the docs as if it were a quiz. Repair the page
for everyone who has that problem.

## 5. Ask again

New agents get every question again, with the repaired docs. Two agents read the same page
differently, so a question that passed can fail now, and a repair can hold a new error. Ask
only the misses of that round a third time. Then write new questions for what changed: a
question that always passes shows nothing.

## Write a task

Start from the code, the tests, an error message or an issue. Do not start from a page: such a question
asks only what the docs already say. Use the words of a user, and leave out the name of the thing
that the answer names.

## Done when

Each miss has a verdict, the second round is marked, and the record has both numbers for each
project.
